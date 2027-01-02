#!/usr/bin/env bash
# An outage is bounded, quiet after its first word, and blames nobody (ASK-2009).
#
# PR #421 round 1 found that the halt from ASK-873 stopped CHARGING issues for a
# dead account but still made noise per tick. Each case below is the reviewer's
# own reproducer, kept verbatim under env-halt-bounds/ (only its repo-root line
# moved with it), and this driver asserts the number each one prints. Every
# number was measured RED on the code before the fix:
#
#   comment-spam2   3 halted runs, 1 outage -> "Not attempted" Linear comments.
#                   Was 3 (one per tick). Must be 1.
#   codex-limit     a Codex outage with --limit 1 on a 3-issue board. Was: one run
#                   walked ASK-811, 812 and 813. Must stop at ASK-811.
#   converge-page   converge after the worker's env halt -> pages. Was 1 (an
#                   exit-7 "Sana could not open a PR" per issue per tick). Must be 0.
#   leak            orphan per-pid files left by dead runs, after one healthy run.
#                   Was 2. Must be 0.
#   unmute-on-skip  one outage, with a middle tick that skipped every issue and
#                   never ran the runner. Was 2 pages and 2 comments. Must be 1
#                   and 1, and a tick where the runner answers must still free
#                   the claim so the NEXT outage pages (2 pages across 2).
#   pickup-spam     "Picked up ... Attempt 1 of 3" notes over 5 ticks of one
#                   outage. Was 5 (unbounded once the charge was gone). Must be
#                   1, and a new attempt after the runner answers must post (2).
#   codex-pickup-spam  the same note over 3 ticks of one CODEX outage, where Sana
#                   answers every tick. Was 3. Must be 1.
#   codex-fixture   every real worker handoff to Codex (44), replayed through the
#                   worker's own decision. Was 0 of 17 outages read as one. Must
#                   be 17 of 17, with 0 of 27 answered runs misread.
#   second-runner-chain  which runner takes a ticket when Codex is down (ASK-3817,
#                   RULE-2026-11-06-C). Until then a Codex outage held every noted ticket
#                   for up to a day, and the cases that pinned the hold, its page and its
#                   claim lived here. The rule says no ticket is held, so they are gone.
set -uo pipefail
# NOT A BILLING TEST (ASK-4311). This suite stubs `claude` on PATH and tests its
# own subject, so its runs take the plan path: KIPI_FLEET_API_KEYS=0 makes the
# worker, the reviewer and the dispatcher call `env -u ANTHROPIC_API_KEY claude`
# exactly as before the fleet door. The door has its own suites
# (test_fleet_api_credit.py, test-dispatch-api-key-gate.sh, test-worker-usage-brake.sh).
export KIPI_FLEET_API_KEYS=0

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
B="$HERE/env-halt-bounds"
PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

# KIPI_TARGET_REPO outranks KIPI_SKEL in the worker, and kipi-dispatch and
# converge export it into every fleet build. A build that ran this suite passed
# it to repro-codex-mute, and the worker cut sana/ask-813 as a worktree of the
# real kipi-system inside a temp folder (2026-12-22). Each repro names its own
# fixture repo through KIPI_SKEL, so the inherited value is dropped here.
run() { env -u KIPI_TARGET_REPO bash "$B/$1.sh" 2>&1 | grep -v 'Terminated'; }

echo "== Codex down: Ergo, Kimi, then Opus take the ticket in the same pass (RULE-2026-11-06-C)"
# rule: RULE-2026-11-06-C. ASK-3817, founder 2026-12-24: "every single ticket should work
# with kimi and ergo and we are not waiting". calls= is every runner that was started, in
# order. A Bedrock link this pass already asked is skipped.
OUT="$(run repro-second-runner-chain)"
want() {  # want <exact line> <what it proves>
  if grep -qxF -- "$1" <<<"$OUT"; then ok "$2"
  else bad "$2" "want [$1] got [$(grep -- "^${1%%[ :]*}[ :]" <<<"$OUT" | head -1)]"; fi
}
want "codex-up calls=codex:primary continued=1 parked=0 down=0 attempts=1 pages=0" "Codex up: Codex takes it, nothing else starts"
want "primary-down calls=codex:primary,codex:secondary continued=1 parked=0 down=0 attempts=1 pages=0" "the first Codex login is down: the other one takes it"
want "primary-crash calls=codex:primary,codex:secondary continued=1 parked=0 down=0 attempts=1 pages=0" "a login that dies with no answer is walked past, not parked on"
want "both-codex-down calls=codex:primary,codex:secondary,ergo,kimi,opus continued=1 parked=0 down=0 attempts=1 pages=0" "both Codex logins down: the Bedrock stand-ins fall through to Opus in the same pass, no page"
if grep -q '^opus-argv: -p --model claude-opus-5 ' <<<"$OUT"; then ok "the last link is claude -p --model claude-opus-5"
else bad "the last link is Opus" "$(grep '^opus-argv' <<<"$OUT")"; fi
want "opus-note: 1" "the Linear note names Opus, not Codex"
want "outage-log: 3" "each dead login and the Bedrock door are one line each in fleet-run.log"
want "opus-refuses calls=codex:primary,codex:secondary,ergo,kimi,opus continued=0 parked=0 down=0 attempts=1 pages=0" "Opus says no while Codex is only down: one charged attempt, no park"
want "refusal-names-opus: 1" "the note names Opus and its own reason"
want "refusal-next-picks: ASK-812 ASK-811 " "the other ticket goes first, and this one is still offered"
want "codex-timeout-tree: stashed=0 kept=1" "a second runner ended by the wall clock keeps its half-done tree (ASK-7777)"
want "stop-why: opened no PR: the second runner did not finish it either" "two refusal texts leave one ledger reason, in fixed words"
want "stop-tickets: pages=2 keys=1 runner-text=0" "converge's stop page for both is one ticket key and carries none of the runner's text"
want "ladder-codex-down calls=codex:primary,codex:secondary,ergo,kimi,opus continued=0 parked=0 down=0 attempts=1 pages=0" "cap-ladder rung 2 walks the same chain"
want "ladder-all-down calls=codex:primary,codex:secondary,ergo,kimi,opus continued=0 parked=0 down=1 attempts=0 pages=0" "rung 2 with every runner down charges the ticket nothing"
want "opus-crash calls=codex:primary,codex:secondary,ergo,kimi,opus continued=0 parked=0 down=1 attempts=0 pages=0" "a last runner that dies with no answer has not answered: no park, no attempt"
want "ladder-opus-crash calls=codex:primary,codex:secondary,ergo,kimi,opus continued=0 parked=0 down=1 attempts=0 pages=0" "the same on rung 2"
want "ladder-codex-scope calls=codex:primary continued=0 parked=0 down=0 attempts=0 pages=0" "a scope refusal with an error exit is an answer: no other runner is asked, no attempt is charged"
want "ladder-opus-refuse-sana calls=codex:primary,codex:secondary,ergo,kimi,opus continued=0 parked=0 down=0 attempts=1 pages=0" "rung 2's last link answered: the hand-over has no unasked links, but that is an answer, not an outage"
want "ergo-down-kimi-up calls=codex:primary,codex:secondary,ergo,kimi continued=1 parked=0 down=0 attempts=1 pages=0" "Ergo is down: the door's Kimi build does the work in the same pass"
want "ergo-refuses calls=codex:primary,codex:secondary,ergo continued=0 parked=0 down=0 attempts=1 pages=0" "a stand-in's own capability refusal is an answer, not a Codex outage"
want "kimi-built-first calls=kimi,codex:primary,codex:secondary,ergo continued=1 parked=0 down=0 attempts=1 pages=0" "the main build already used Kimi: the second runner skips it and reaches Ergo"
want "ladder-credits-ergo calls=codex:primary,codex:secondary,ergo continued=0 parked=0 down=0 attempts=1 pages=0" "both Codex logins are out of credits: Ergo takes cap-ladder rung 2"
want "ladder-credits-ergo-build: commits=1 halted=0" "rung 2 gives a build by Ergo, committed under its name, and the run is not halted"
want "ergo-down-kimi-up-build: ergo=0 kimi=1" "a Kimi build is committed under Kimi's name"
want "ladder-credits-ergo-no calls=codex:primary,codex:secondary,ergo,kimi,opus continued=1 parked=0 down=0 attempts=1 pages=0" "Ergo's refusal on rung 2 is one answer: no runner is asked twice in the pass"
want "ladder-ergo-fall-kimi-no calls=codex:primary,codex:secondary,ergo,kimi,opus continued=1 parked=0 down=0 attempts=1 pages=0" "an internal Ergo-to-Kimi fall counts Kimi as asked: the hand-over does not run it twice"
want "all-down calls=codex:primary,codex:secondary,ergo,kimi,opus continued=0 parked=0 down=1 attempts=0 pages=0" "Opus down too: one log line, no park, no attempt, no page"
want "all-down-comments: 0" "an outage writes no Linear comment"
want "all-down-completed-notes: 0" "two passes of an outage post no 'Worker run completed'"
want "all-down-parked-lines: 0" "the log of an unparked ticket never says parked"
want "all-down-outage-log-after-2: 4" "a second pass the same day logs no link twice"
want "finish-all-down calls=codex:primary,codex:secondary,ergo,kimi,opus continued=0 parked=0 down=1 attempts=0 pages=0" "a finish run on an open PR meets the same outage"
want "finish-all-down-records: failed failed" "an outage is not recorded as a finish that ran"
want "all-down-env-halt: True" "the mark converge reads to charge and page nothing is set"
want "all-down-next-picks: ASK-812 ASK-811 " "the next pass offers the other ticket first, and this one after it"
want "all-down-picks-after-an-hour: ASK-811 ASK-812 " "an hour later the ticket is back in its ordinary place"
want "noted-picks: ASK-811 ASK-812 " "an old outage note and a live claim on this Mac hold nothing"

# A BUILDER BEHIND fleet-run.sh CANNOT MOVE THE BRANCH IT BUILDS ON (ASK-3817).
DOOR_OUT="$(run repro-build-branch-door)"
for row in reset checkout rebase amend; do
  if grep -qxF "$row start_kept=1 edit_on_branch=1" <<<"$DOOR_OUT"; then
    ok "the builder's git $row is refused: the start commit and the edit stay on the build branch"
  else
    bad "the builder's git $row moved the branch" "$(grep "^$row " <<<"$DOOR_OUT")"
  fi
done
if grep -qxF "non-git-build rc=0 edit=1" <<<"$DOOR_OUT"; then
  ok "a build tree that is not a git worktree still reaches the probe and builds"
else
  bad "a non-git build tree is refused before the probe" "$(grep '^non-git-build' <<<"$DOOR_OUT")"
fi
NESTED_OUT="$(run repro-nested-build-git)"
if grep -qxF "nested git_status=1" <<<"$NESTED_OUT"; then
  ok "a nested fleet build reaches real git instead of recursing between the two guard wrappers"
else
  bad "a nested fleet build recursed between the inner and outer git wrappers" "$(grep '^nested ' <<<"$NESTED_OUT")"
fi
if grep -qxF "hook-scope repo_hook=1" <<<"$DOOR_OUT"; then
  ok "the build guard's hooks path is scoped to the build tree: a temp repo's own pre-commit hook still runs"
else
  bad "the build guard replaced repo-local hooks outside the build tree" "$(grep '^hook-scope ' <<<"$DOOR_OUT")"
fi

# `codex-down`: this part alone. It is ASK-3817's own proof, repeated by the order's verify;
# GitHub runs the whole suite.
if [ "${1:-}" = "codex-down" ]; then
  echo; echo "  $PASS passed, $FAIL failed"
  [ "$FAIL" -eq 0 ]; exit
fi

echo "== one outage, one Linear comment"
OUT="$(run repro-comment-spam2)"
N="$(printf '%s\n' "$OUT" | grep -A1 "commentCreate calls carrying 'Not attempted'" | tail -1 | tr -dc '0-9')"
P="$(printf '%s\n' "$OUT" | sed -n 's/.*pages fired across 3 halted runs (deduped): \([0-9]*\).*/\1/p')"
if [ "${P:-x}" = "1" ] && [ "${N:-x}" = "1" ]; then
  ok "3 halted runs in one outage: 1 page and 1 'Not attempted' comment"
else
  bad "one outage writes one comment and one page" "pages=${P:-?} comments=${N:-?}: $(printf '%s' "$OUT" | tail -4 | tr '\n' '|')"
fi

echo "== converge stays quiet on a machine outage when the issue already has a PR"
# PR #421 round 15, major: converge read env_halt only in its no-PR branch, so
# a halted rework round on an open PR paged exit 7 ("review produced no
# verdict") every tick, blaming the review for a machine outage.
OUT="$(run repro-converge-page-with-pr)"
RC="$(printf '%s\n' "$OUT" | sed -n 's/^--- converge rc=\([0-9]*\).*/\1/p' | tail -1)"
P="$(printf '%s\n' "$OUT" | sed -n 's/^--- page count: \([0-9]*\).*/\1/p' | tail -1)"
if [ "${P:-x}" = "0" ] && [ "${RC:-x}" = "9" ]; then
  ok "a halted rework round on an open PR exits 9 with no page"
else
  bad "converge reads env_halt before the PR logic" "rc=${RC:-?} pages=${P:-?}"
fi

echo "== a Codex outage does not walk the queue past --limit"
OUT="$(run repro-codex-limit)"
if grep -q "ASK-811 the second runner is unavailable" <<<"$OUT" \
   && ! grep -qE "ASK-81[23] the second runner is unavailable" <<<"$OUT"; then
  ok "--limit 1 on a 3-issue board stops at ASK-811"
else
  bad "the run stops at the first Codex refusal" "$(grep -E 'second runner' <<<"$OUT" | tr '\n' '|' | cut -c1-400)"
fi

echo "== converge does not page for a machine outage"
OUT="$(run repro-converge-page)"
P="$(printf '%s\n' "$OUT" | sed -n 's/^--- page count: \([0-9]*\).*/\1/p' | tail -1)"
if [ "${P:-x}" = "0" ]; then
  ok "converge after an env halt files no exit-7 ticket"
else
  bad "converge stays quiet on an env halt" "page count=${P:-?}"
fi

echo "== the CLI's hook-teardown lines never sink a real outage"
# Every hook event the noise rule names, at column 0 and indented by 3 (PR #421
# rounds 3 and 4: the widening had no case of its own, and the rule was
# column-0 anchored while the marker rule tolerates 3 spaces).
LIB="$HERE/../env-failure-lib.sh"
LIMIT="You've hit your weekly limit · resets Sep 22 at 2pm (America/Los_Angeles)"
MISSED=""
for ev in SessionEnd SessionStart Stop SubagentStop PreCompact Notification UserPromptSubmit PreToolUse PostToolUse; do
  for pad in "" "   "; do
    payload="$(printf '%s\n%s%s hook [node "x.mjs"] failed: Hook cancelled' "$LIMIT" "$pad" "$ev")"
    ( . "$LIB"; is_environmental "$payload" ) || MISSED="$MISSED ${ev}(pad=${#pad})"
  done
done
if [ -z "$MISSED" ]; then
  ok "a limit line beside any of 9 hook-teardown lines, at column 0 or indented 3, is an outage"
else
  bad "hook teardown noise is ignored for every event" "charged anyway:$MISSED"
fi
OUT="$(run repro-indent-noise)"
if grep -q "^3-space indent *-> OUTAGE" <<<"$OUT"; then
  ok "the reviewer's indented-teardown reproducer reads as an outage"
else
  bad "an indented teardown line does not sink an outage" "$(grep -E 'indent' <<<"$OUT" | tr '\n' '|')"
fi
# and the negative: a hook-failure line ALONE is not an outage (a timeout kill)
if ( . "$LIB"; is_environmental 'Stop hook [node "x.mjs"] failed: Hook cancelled' ); then
  bad "hook noise alone is not an outage" "a lone teardown line was excused"
else
  ok "a lone teardown line (a timeout kill) is still the issue's"
fi

echo "== a tick that never reached the runner does not re-arm the page"
# PR #421 round 5, major: the release after the loop was unconditional, so a
# tick that skipped every issue (attempt cap, --issue onto a capped issue)
# re-armed the page mid-outage.
OUT="$(run repro-unmute-on-skip)"
P1="$(printf '%s\n' "$OUT" | sed -n 's/^=== PAGES for ONE continuous outage: \([0-9]*\).*/\1/p')"
C1="$(printf '%s\n' "$OUT" | sed -n "s/^=== permanent Linear comments carrying 'Not attempted': \([0-9]*\).*/\1/p")"
P2="$(printf '%s\n' "$OUT" | sed -n 's/^=== PAGES across two outages split by a healthy tick: \([0-9]*\).*/\1/p')"
if [ "${P1:-x}" = "1" ] && [ "${C1:-x}" = "1" ]; then
  ok "a skipped tick inside one outage: still 1 page and 1 'Not attempted' comment"
else
  bad "a tick that never ran the runner keeps the outage claim" "pages=${P1:-?} comments=${C1:-?}"
fi
if [ "${P2:-x}" = "2" ]; then
  ok "a tick where the runner answers frees the claim: the next outage pages again"
else
  bad "the claim is released once the runner answers" "pages across two outages=${P2:-?} (1 = a permanent mute)"
fi

echo "== one outage, one pickup note"
# PR #421 round 6, major: the pickup note is posted before the runner is
# reached, so every tick of an outage wrote another "Attempt 1 of 3".
OUT="$(run repro-pickup-spam)"
N1="$(printf '%s\n' "$OUT" | sed -n "s/^=== 'Picked up' notes across 5 ticks of ONE outage: \([0-9]*\).*/\1/p")"
N2="$(printf '%s\n' "$OUT" | sed -n "s/^=== 'Picked up' notes after the runner answered twice: \([0-9]*\).*/\1/p")"
if [ "${N1:-x}" = "1" ]; then
  ok "5 ticks of one outage write 1 'Picked up' note"
else
  bad "one outage writes one pickup note" "notes=${N1:-?}"
fi
if [ "${N2:-x}" = "2" ] && grep -q 'Attempt 2 of 3' <<<"$OUT"; then
  ok "once the runner answers, the next attempt posts its own note (Attempt 2 of 3)"
else
  bad "the pickup note comes back after the outage" "notes=${N2:-?} (1 = muted for good)"
fi

echo "== one Codex outage, one pickup note"
# PR #421 round 7, major: Sana's healthy run cleared the mark every tick and
# the Codex outage branch never set it, so the note repeated per tick.
OUT="$(run repro-codex-pickup-spam)"
N="$(printf '%s\n' "$OUT" | sed -n 's/^--- commentCreate calls carrying "Picked up by the autonomous worker": \([0-9]*\).*/\1/p')"
if [ "${N:-x}" = "1" ]; then
  ok "3 ticks of one Codex outage write 1 'Picked up' note"
else
  bad "one Codex outage writes one pickup note" "notes=${N:-?}"
fi

echo "== every real Codex handoff, replayed"
# PR #421 round 8, major: `codex exec` prints a transcript, so the every-line
# rule never matched a real Codex outage and 17 issues were parked for one.
OUT="$(bash "$B/replay-codex-fixture.sh" 2>&1)"
O="$(printf '%s\n' "$OUT" | sed -n 's/^=== real Codex outages read as an outage: \([0-9]*\) of \([0-9]*\).*/\1\/\2/p')"
A="$(printf '%s\n' "$OUT" | sed -n 's/^=== real answered Codex runs read as an outage: \([0-9]*\) of \([0-9]*\).*/\1\/\2/p')"
if [ "${O:-x}" = "17/17" ] && [ "${A:-x}" = "0/27" ] && grep -q '^decision: codex_env_reason' <<<"$OUT"; then
  ok "17 of 17 real Codex outages read as outages, 0 of 27 answered runs misread"
else
  bad "the worker's Codex decision reads the real fixture" "outages=${O:-?} answered-misread=${A:-?} $(grep -E '^decision|mismatches' <<<"$OUT" | tr '\n' '|' | cut -c1-300)"
fi
# Two cases built from REAL lines, for the two halves the fixture alone cannot
# reach: an outage line ABOVE the end (echoed in the prompt) with the run ending
# in a real answer, and a real non-outage ERROR line after a real outage line.
LIB="$HERE/../env-failure-lib.sh"
FIXC="$HERE/fixtures/worker-env-halt/codex-outages-2026-09-23.json"
ADV="$(python3 - "$FIXC" <<'PYA'
import json, sys
fx = json.load(open(sys.argv[1]))
out = next(r for r in fx["runs"] if r["issue"] == "ASK-1126")["tail"][-1]
ans = next(r for r in fx["runs"] if r["label"] == "answered" and r["rc"] == 0)["tail"]
nf = next(l for r in fx["runs"] for l in r["error_lines"] if l.startswith("ERROR: file or directory not found"))
print(json.dumps({"echoed": "\n".join(fx["banner"] + [out] + ans), "mixed": "\n".join(fx["banner"] + [out, nf]),
                  "quoted": "\n".join(fx["banner"] + ["You are Codex.", "codex", ans[-1], out, "tokens used", "17,704"])}))
PYA
)"
ECHOED="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["echoed"])' "$ADV" 2>/dev/null)"
MIXED="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["mixed"])' "$ADV" 2>/dev/null)"
QUOTED="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["quoted"])' "$ADV" 2>/dev/null)"
# An empty case reads as "not an outage" and would pass the two checks below
# without testing anything (it did, once, while this was being written).
if [ -z "$ECHOED" ] || [ -z "$MIXED" ] || [ -z "$QUOTED" ]; then
  bad "the adversarial Codex cases could be built from the fixture" "a case came back empty; the checks below would pass vacuously"
fi
if ( . "$LIB"; codex_env_reason "$ECHOED" 1 >/dev/null ); then
  bad "an outage line above a real answer is not an outage" "an echoed limit line was read as the machine's"
else
  ok "a real outage line above a real answer (the echoed prompt) is not an outage"
fi
if ( . "$LIB"; codex_env_reason "$MIXED" 1 >/dev/null ); then
  bad "a real non-outage ERROR line at the end is the issue's" "a mixed ERROR block was read as an outage"
else
  ok "a real outage line followed by a real non-outage ERROR line is not an outage"
fi
# PR #421 round 9, minor: the model's own message ending in a quoted limit line,
# then Codex's token trailer. Under a "codex" header it is the model talking.
if ( . "$LIB"; codex_env_reason "$QUOTED" 1 >/dev/null ); then
  bad "a limit line in the model's own message is not an outage" "a quoted ERROR line under 'codex' was read as the machine's"
else
  ok "a real outage line quoted as the model's last message line is not an outage"
fi
REAL_OUT="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["mixed"].rsplit(chr(10),1)[0])' "$ADV")"
if ( . "$LIB"; codex_env_reason "$REAL_OUT" 0 >/dev/null ); then
  bad "a Codex run that exited 0 is not an outage" "rc=0 was read as an outage"
else
  ok "the same outage transcript with rc=0 is not an outage (every real one exited 1)"
fi

echo "== a claim with no epoch still ages out"
# PR #421 round 10, minor: a holder with no epoch (a failed write, a run killed
# between the mkdir and the write) never expired, so no outage could page
# again. Its age now falls back to the claim
# directory's mtime; a FRESH epochless claim (the racer's view of another run's
# mkdir) must still dedupe.
EPO="$(mktemp -d)"
age_dir() { python3 -c 'import os,sys,time; t=time.time()-int(sys.argv[2]); os.utime(sys.argv[1],(t,t))' "$1" "$2"; }
mkdir -p "$EPO/old/env-alert.claim" "$EPO/fresh/env-alert.claim"
age_dir "$EPO/old/env-alert.claim" 172800
OP=$( ( . "$LIB"; env_alert_claim "$EPO/old" 86400 ) && echo yes || echo no)
FP=$( ( . "$LIB"; env_alert_claim "$EPO/fresh" 86400 ) && echo yes || echo no)
if [ "$OP" = yes ]; then
  ok "an epochless claim two days old may page again"
else
  bad "an epochless claim ages out" "may-page=$OP (no = muted for good)"
fi
if [ "$FP" = no ]; then
  ok "a fresh epochless claim still dedupes the page"
else
  bad "a fresh epochless claim is not taken over" "may-page=$FP"
fi

echo "== round 11: a quoted 529, a takeover that nests"
# Minor: the 529 marker ended in `.*`. The real line is from the captured
# fixture (limit-charges-2026-09-23.json, ASK-353/355); the prose variant keeps
# its first sentence and replaces the CLI's tail with an agent's.
R529="$(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
o = next(f["agent_output"] for f in d["payload"]["failures"] if "529" in str(f["agent_output"]))
print(o if isinstance(o, str) else "\n".join(o))' "$HERE/fixtures/worker-env-halt/limit-charges-2026-09-23.json" 2>/dev/null)"
P529="${R529%% —*}, and I have since fixed the flaky test and pushed."
if [ -z "$R529" ]; then
  bad "the real 529 line is read from the fixture" "empty: the checks below would pass vacuously"
elif ( . "$LIB"; is_environmental "$R529" ) && ! ( . "$LIB"; is_environmental "$P529" ); then
  ok "the real 529 line is an outage; the same status followed by agent prose is not"
else
  bad "the 529 marker admits only the CLI's sentence" "real=$( ( . "$LIB"; is_environmental "$R529" ) && echo outage || echo issue) prose=$( ( . "$LIB"; is_environmental "$P529" ) && echo outage || echo issue)"
fi
# Nit: mv onto an existing .expired dir nested the claim inside it.
NST="$(mktemp -d)"
mkdir -p "$NST/env-alert.claim"
printf 'pid=1 claimed_at=x epoch=%s\n' "$(( $(date +%s) - 172800 ))" > "$NST/env-alert.claim/holder"
mkdir -p "$NST/env-alert.claim.expired.$$"
if ( . "$LIB"; env_alert_claim "$NST" 86400 ) && [ ! -d "$NST/env-alert.claim.expired.$$/env-alert.claim" ] \
   && grep -q "epoch=" "$NST/env-alert.claim/holder" 2>/dev/null; then
  ok "an expired claim is taken over by rename, never nested in a stale directory"
else
  bad "the takeover renames rather than nests" "$(find "$NST" | sed "s#$NST##" | tr '\n' ' ')"
fi

echo "== the main outage claim ages out after a day"
# PR #421 round 12, minor: released only by a run that hears the runner, the
# main claim outlived an outage whenever the queue stayed empty after it, and
# the next outage paged nobody (no launchd label carries exit 9 either).
OUT="$(run repro-main-claim-ages)"
PA="$(printf '%s\n' "$OUT" | sed -n 's/^=== pages for a new outage under a claim two days old: \([0-9]*\).*/\1/p')"
PB="$(printf '%s\n' "$OUT" | sed -n 's/^=== pages for the same outage under a claim two minutes old: \([0-9]*\).*/\1/p')"
if [ "${PA:-x}" = "1" ] && [ "${PB:-x}" = "0" ]; then
  ok "a main claim two days old pages the new outage; one two minutes old still dedupes"
else
  bad "the main claim ages out but still dedupes" "two-days-old=${PA:-?} two-minutes-old=${PB:-?}"
fi

echo "== the loser of a takeover race stays quiet"
# PR #421 round 13, minor: two runs read the old claim as expired; the winner
# made a fresh claim and the loser's mv took it, so both paged. Replayed
# deterministically: the loser's first age read is the stale "expired".
RST="$(mktemp -d)"
mkdir -p "$RST/env-alert.claim"
printf 'pid=WINNER claimed_at=now epoch=%s\n' "$(date +%s)" > "$RST/env-alert.claim/holder"
(
  . "$LIB"
  eval "$(declare -f _env_claim_older_than | sed '1s/_env_claim_older_than/_real_older_than/')"
  _env_claim_older_than() { if [ ! -e "$RST/.stale" ]; then : > "$RST/.stale"; return 0; fi; _real_older_than "$@"; }
  env_alert_claim "$RST" 86400
) 2>"$RST/.err" && LOSER=paged || LOSER=quiet
HOLDER="$(cut -d' ' -f1 "$RST/env-alert.claim/holder" 2>/dev/null)"
if [ "$LOSER" = quiet ] && [ "$HOLDER" = "pid=WINNER" ] && [ ! -s "$RST/.err" ]; then
  ok "the race loser does not page, leaves the winner's claim in place and prints nothing"
else
  bad "a takeover race pages once" "loser=$LOSER holder=${HOLDER:-none} stderr=$(head -c 200 "$RST/.err" 2>/dev/null)"
fi

echo "== the requeue tool reads a large merged worker without SIGPIPE"
# Found live on 2026-09-23, the morning ASK-2009 merged: redrive-unattempted.sh
# refused with "the environmental halt is not on origin/main yet" while main held
# it. Its check was `printf "$MERGED_WORKER" | grep -q` under `set -euo
# pipefail`: grep -q exits at the first match, printf takes SIGPIPE on a file
# past the pipe buffer, and the pipe returns 141. The real merged worker is that
# large. Both directions, on a throwaway repo whose main holds the real worker:
RQ="$(mktemp -d)"; RQS="$HERE/../redrive-unattempted.sh"
rq_repo() {  # rq_repo <dir> <worker-file>
  git init -q --bare "$1/origin.git" && git -C "$1/origin.git" symbolic-ref HEAD refs/heads/main; git init -q "$1/skel"
  git -C "$1/skel" config user.email t@t; git -C "$1/skel" config user.name t
  mkdir -p "$1/skel/q-system/.q-system/scripts"; cp "$2" "$1/skel/q-system/.q-system/scripts/linear-worker.sh"
  git -C "$1/skel" add -A; git -C "$1/skel" commit -qm seed
  git -C "$1/skel" remote add origin "$1/origin.git"; git -C "$1/skel" push -q origin HEAD:main 2>/dev/null
  git -C "$1/skel" fetch -q origin 2>/dev/null
}
mkdir -p "$RQ/with" "$RQ/without" "$RQ/state"
rq_repo "$RQ/with" "$HERE/../linear-worker.sh"
grep -v 'is_environmental' "$HERE/../linear-worker.sh" > "$RQ/worker-without.sh"
rq_repo "$RQ/without" "$RQ/worker-without.sh"
KIPI_SKEL="$RQ/with/skel" KIPI_STATE_DIR="$RQ/state" bash "$RQS" --dry ASK-1 > "$RQ/with.out" 2>&1; RQ_WITH=$?
KIPI_SKEL="$RQ/without/skel" KIPI_STATE_DIR="$RQ/state" bash "$RQS" --dry ASK-1 > "$RQ/without.out" 2>&1; RQ_WITHOUT=$?
# The premise, checked on its own (PR #423 review, minor): the worker must be
# past the pipe buffer or the case below cannot tell the fix from the bug.
if [ "$(wc -c < "$HERE/../linear-worker.sh")" -gt 65536 ]; then
  ok "the real worker is past the pipe buffer ($(wc -c < "$HERE/../linear-worker.sh" | tr -d ' ') bytes), so this case can see the SIGPIPE"
else
  bad "the real worker is past the pipe buffer" "only $(wc -c < "$HERE/../linear-worker.sh" | tr -d ' ') bytes: grow the fixture, the case below proves nothing"
fi
if [ "$RQ_WITH" = "0" ] && grep -q "halt is present" "$RQ/with.out"; then
  ok "the real merged worker (past the pipe buffer) reads as having the halt"
else
  bad "the requeue tool sees the halt in a large merged worker" "rc=$RQ_WITH: $(head -2 "$RQ/with.out" | tr '\n' '|')"
fi
if [ "$RQ_WITHOUT" = "2" ] && grep -q "^REFUSED" "$RQ/without.out"; then
  ok "a merged worker without the halt is still refused (exit 2)"
else
  bad "the requeue tool still refuses a worker without the halt" "rc=$RQ_WITHOUT"
fi

echo "== the CLI's trust warning never sinks a real outage"
# PR #421 round 16, minor. The CLI prints "Ignoring N permissions.allow entries
# ... this workspace has not been trusted" as its own line (22 times in the
# worker log; ASK-757's window in limit-charges-2026-09-23.json carries one).
# Beside a real limit line it made is_environmental false and charged the
# attempt. Both lines below are real, read from the fixture; their pairing is
# constructed, since the 64 real outage windows carry the limit line bare.
TW="$(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
for f in d["payload"]["failures"]:
    o = f["agent_output"]; o = o if isinstance(o, list) else o.split("\n")
    for l in o:
        if l.startswith("Ignoring ") and "has not been trusted" in l:
            print(l); raise SystemExit' "$HERE/fixtures/worker-env-halt/limit-charges-2026-09-23.json" 2>/dev/null)"
if [ -z "$TW" ]; then
  bad "the real trust warning is read from the fixture" "empty: the checks below would pass vacuously"
elif ( . "$LIB"; is_environmental "$(printf '%s\n%s' "$TW" "$LIMIT")" ) \
     && ! ( . "$LIB"; is_environmental "$TW" ); then
  ok "a real limit line beside the CLI's trust warning is an outage; the warning alone is not"
else
  bad "the trust warning is noise, not speech" "limit+warning=$( ( . "$LIB"; is_environmental "$(printf '%s\n%s' "$TW" "$LIMIT")" ) && echo outage || echo charged) warning-alone=$( ( . "$LIB"; is_environmental "$TW" ) && echo outage || echo issue)"
fi

echo "== a dead run's per-pid files are swept"
OUT="$(run repro-leak)"
A="$(printf '%s\n' "$OUT" | sed -n 's/^after: *\([0-9]*\) orphan.*/\1/p')"
BEF="$(printf '%s\n' "$OUT" | sed -n 's/^before: *\([0-9]*\) orphan.*/\1/p')"
if [ "${BEF:-x}" = "2" ] && [ "${A:-x}" = "0" ]; then
  ok "2 planted orphans from dead pids are gone after one healthy run"
else
  bad "orphans are swept" "before=${BEF:-?} after=${A:-?}"
fi

echo
echo "  $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
