#!/usr/bin/env bash
# Pairs with review-redrive.py (ASK-352): a PR whose REVIEWER refused has no
# selector that re-enters it, and `failure` on that slot means two opposite
# things.
#
# THE PROPERTY UNDER TEST is the DISCRIMINATION, not either branch alone. A
# selector that answers `rework` for everything passes any test that only checks
# #82; a selector that answers `re-review` for everything passes any test that
# only checks #80. Every case below is therefore paired against its opposite,
# and the pairs are built to be byte-identical everywhere except the one field
# that is supposed to decide.
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SEL="$REPO_ROOT/q-system/.q-system/scripts/review-redrive.py"
[ -f "$SEL" ] || { echo "FATAL: review-redrive.py not found at $SEL" >&2; exit 1; }
SEL="${REVIEW_REDRIVE_UNDER_TEST:-$SEL}"

WORK="$(mktemp -d)"
# THE LANE RULE READS NOTHING LIVE HERE (ASK-4095): an empty ticket table and
# lanes dir, so no run reaches Linear or the real ~/.config/kipi/lanes.
printf '{}' > "$WORK/lane-tickets.json"; mkdir -p "$WORK/lanes"
export KIPI_LANE_TICKETS="$WORK/lane-tickets.json" KIPI_LANES_DIR="$WORK/lanes"
# AND NEITHER DOES THE PARK LOOKUP (ASK-872). review-redrive.py now reads the
# linked issue's labels from Linear, and the fixture ids in this file are REAL
# issue ids: on the first run of that change ASK-297 and ASK-302 came back
# carrying `needs-scope`, so two cases failed because the board had moved on,
# not because the selector was wrong. An offline suite pins every external the
# script touches -- `gh` is already stubbed below, this is Linear's turn.
# Port 1 refuses instantly: no DNS wait, no 30s socket timeout, and the park
# reader's fail-open arm is what every case here then exercises.
export KIPI_LINEAR_API_URL="http://127.0.0.1:1/graphql" KIPI_LINEAR_API_KEY="offline-fixture"
trap 'rm -rf "$WORK"' EXIT
PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); echo "  ok   - $1"; }
bad() { FAIL=$((FAIL+1)); echo "  FAIL - $1"; }

RECORDS="$WORK/records"; mkdir -p "$RECORDS"
BIN="$WORK/bin"; mkdir -p "$BIN"

# --- the notify sink, stubbed for EVERY case in this file --------------------
# NOT just for the escalation cases. review-redrive escalates from inside
# `select`, so any case that reaches a spent attempt calls the sink. With no
# stub that is the REAL slack-notify.sh -- a live data path in a test suite,
# quiet only because no webhook resolves on this machine. Quiet-because-
# unconfigured is not isolation; it is a leak waiting for the day a webhook
# exists. The fable-discipline lint blocks this class, and it caught me here.
PAGES="$WORK/pages.txt"; : > "$PAGES"
cat > "$BIN/notify.sh" <<EOS
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$PAGES"
EOS
chmod +x "$BIN/notify.sh"
pages_count() { wc -l < "$PAGES" | tr -d ' '; }

# --- the board, stubbed at the gh seam --------------------------------------
# review-redrive reads PRs through ci-redrive's list_prs, which shells `gh`. The
# stub prints whatever board the case under test set up, so no case can reach
# GitHub and no case depends on the real board's state at the moment it runs.
cat > "$BIN/gh" <<'EOS'
#!/usr/bin/env bash
cat "$BOARD"
EOS
chmod +x "$BIN/gh"

# A PR entry with a failing reviewer slot. Everything except pr/branch/sha is
# fixed, so a difference in outcome can only come from the verdict record.
pr_entry() {   # pr_entry <number> <issue-lower> <sha>
  cat <<EOS
{"number": $1, "headRefName": "sana/$2", "headRefOid": "$3",
 "url": "https://example.invalid/pr/$1", "title": "work ($(echo "$2" | tr a-z A-Z))",
 "isDraft": false, "isCrossRepository": false,
 "statusCheckRollup": [
   {"__typename": "StatusContext", "context": "kipi/codex-approved", "state": "FAILURE"},
   {"__typename": "CheckRun", "name": "validate", "status": "COMPLETED", "conclusion": "SUCCESS"}
 ]}
EOS
}

record() {   # record <pr> <verdict> <stated> <usable-json> <head-sha> [review-file]
  python3 - "$RECORDS/pr-$1.verdict.json" "$1" "$2" "$3" "$4" "$5" "${6:-}" <<'PY'
import json, sys
out, pr, verdict, stated, usable, sha, review = sys.argv[1:8]
rec = {"pr": int(pr), "issue": "ASK-TEST", "verdict": verdict, "stated": stated,
       "derived": "", "source": "findings", "engine": "codex",
       "round": 1, "review": review, "head_sha": sha, "ts": "now"}
if usable != "omit":
    rec["usable"] = (usable == "true")
json.dump(rec, open(out, "w"), indent=2)
PY
}

select_all() {
  env PATH="$BIN:$PATH" BOARD="$WORK/board.json" KIPI_NOTIFY="$BIN/notify.sh" \
    python3 "$SEL" --repo-dir "$WORK" --records-dir "$RECORDS" select --all 2>/dev/null
}
action_for() {   # action_for <pr>
  select_all | awk -F'\t' -v pr="$1" '$3 == pr {print $1}'
}


# --- lane cases (ASK-4095) helpers -------------------------------------------
iso_ago() { python3 -c 'import datetime,sys; print((datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(hours=float(sys.argv[1]))).strftime("%Y-%m-%dT%H:%M:%SZ"))' "$1"; }
lane_marker() {  # lane_marker <id> <hours-from-now, negative = expired>
  python3 -c 'import datetime,json,sys; u=datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(hours=float(sys.argv[2])); json.dump({"issue":sys.argv[1],"agent":"rules-to-code","since":"2026-11-08T20:00:00Z","until":u.strftime("%Y-%m-%dT%H:%M:%SZ")}, open(sys.argv[3],"w"))' "$1" "$2" "$KIPI_LANES_DIR/$1.json"
}
lane_ticket() {  # lane_ticket <id> <state> <started-hours-ago> | lane_ticket UNREADABLE
  if [ "$1" = "UNREADABLE" ]; then printf '"UNREADABLE"' > "$KIPI_LANE_TICKETS"; return; fi
  python3 -c 'import json,sys; json.dump({sys.argv[1]: {"state": sys.argv[2], "startedAt": sys.argv[3]}}, open(sys.argv[4],"w"))' "$1" "$2" "$(iso_ago "$3")" "$KIPI_LANE_TICKETS"
}
lane_reset() { printf '{}' > "$KIPI_LANE_TICKETS"; find "$KIPI_LANES_DIR" -name '*.json' -exec mv {} "$KIPI_LANES_DIR/.." \; 2>/dev/null; }

echo "== review-redrive =="

# --- pair 1: the #80 / #82 collision, the reason this script exists ----------
# BOTH records say verdict REQUEST CHANGES and BOTH say stated REQUEST CHANGES,
# because #80's stated verdict was read out of the prompt's own echoed grading
# rule. The ONLY difference is `usable`. If the selector reads the verdict, or
# the status, both come out the same and one of them is wrong.
printf '[%s,%s]\n' "$(pr_entry 80 ask-317 aaaa1111)" "$(pr_entry 82 ask-315 bbbb2222)" > "$WORK/board.json"
record 80 "REQUEST CHANGES" "REQUEST CHANGES" false aaaa1111
record 82 "REQUEST CHANGES" "REQUEST CHANGES" true  bbbb2222
A80="$(action_for 80)"; A82="$(action_for 82)"
[ "$A80" = "re-review" ] && ok "a phantom REQUEST CHANGES routes to re-review (#80 shape)" \
  || bad "phantom REQUEST CHANGES routed to '$A80', want re-review"
[ "$A82" = "rework" ] && ok "a real REQUEST CHANGES routes to rework (#82 shape)" \
  || bad "real REQUEST CHANGES routed to '$A82', want rework"
[ -n "$A80" ] && [ "$A80" != "$A82" ] && ok "identical verdicts, opposite actions -- usable is what decided" \
  || bad "both routed to '$A80' -- the selector is not discriminating"

# --- pair 2: an unusable APPROVE is still a review that never ran ------------
# 11 merged PRs carried exactly this. An approval nobody wrote must not read as
# terminal just because the word is APPROVE.
printf '[%s,%s]\n' "$(pr_entry 60 ask-260 cccc3333)" "$(pr_entry 67 ask-267 dddd4444)" > "$WORK/board.json"
record 60 "APPROVE" "REQUEST CHANGES" false cccc3333
record 67 "APPROVE WITH NITS" "APPROVE WITH NITS" true dddd4444
A60="$(action_for 60)"; A67="$(action_for 67)"
[ "$A60" = "re-review" ] && ok "an unusable APPROVE routes to re-review" \
  || bad "unusable APPROVE routed to '$A60', want re-review"
[ -z "$A67" ] && ok "a usable approval is terminal here and is not offered" \
  || bad "usable approval routed to '$A67' -- this script must not touch the merge side"

# --- pair 3: drift outranks the verdict -------------------------------------
# Same usable record, same REQUEST CHANGES; only the head sha differs from what
# was reviewed. A verdict about a diff that is no longer there is not a spec.
printf '[%s,%s]\n' "$(pr_entry 90 ask-290 eeee5555)" "$(pr_entry 91 ask-291 ffff6666)" > "$WORK/board.json"
record 90 "REQUEST CHANGES" "REQUEST CHANGES" true 0000dead
record 91 "REQUEST CHANGES" "REQUEST CHANGES" true ffff6666
A90="$(action_for 90)"; A91="$(action_for 91)"
[ "$A90" = "re-review" ] && ok "a verdict at a stale sha routes to re-review" \
  || bad "stale-sha verdict routed to '$A90', want re-review"
[ "$A91" = "rework" ] && ok "the same verdict at the current sha routes to rework" \
  || bad "current-sha verdict routed to '$A91', want rework"

# --- case 4: no record at all is ABSENT and belongs to another issue ---------
# The refusal is the point. Manufacturing a review for a PR whose producer never
# ran would hide the missing producer, which is the harder bug (ASK-318).
#
# THE RECORDLESS PR SHARES ITS BOARD WITH A NORMAL ONE, AND THAT IS THE ASSERTION.
# The first cut put PR #95 on a board by itself and asserted the output was
# EMPTY. A mutant that dropped the `record is None` guard SURVIVED it: passing
# None into classify() raises, the whole select run dies, and a dead run prints
# exactly the same empty output as a correct skip. Absence is not evidence of a
# mechanism. With #97 alongside, the skip has to be a SKIP -- the run must
# survive #95 and still reach #97 -- so a crash now fails the case instead of
# satisfying it.
printf '[%s,%s]\n' "$(pr_entry 95 ask-295 7777aaaa)" "$(pr_entry 97 ask-297 7777bbbb)" > "$WORK/board.json"
rm -f "$RECORDS/pr-95.verdict.json"
record 97 "REQUEST CHANGES" "REQUEST CHANGES" true 7777bbbb
A95="$(action_for 95)"; A97="$(action_for 97)"
[ -z "$A95" ] && ok "a failing slot with NO verdict record is left to ASK-318" \
  || bad "absent record routed to '$A95' -- it must be left alone"
[ "$A97" = "rework" ] && ok "the recordless PR is SKIPPED, not fatal -- the run reaches #97" \
  || bad "after the recordless PR the run yielded '$A97' for #97 -- it died instead of skipping"

# --- case 5: a green reviewer slot is never offered --------------------------
# Guards against a selector keyed on the record alone: a stale REQUEST CHANGES
# record next to a slot that has since gone green must not re-enter the PR.
cat > "$WORK/board.json" <<'EOS'
[{"number": 96, "headRefName": "sana/ask-296", "headRefOid": "8888bbbb",
  "url": "https://example.invalid/pr/96", "title": "work (ASK-296)", "isDraft": false,
  "statusCheckRollup": [
    {"__typename": "StatusContext", "context": "kipi/codex-approved", "state": "SUCCESS"}]}]
EOS
record 96 "REQUEST CHANGES" "REQUEST CHANGES" true 8888bbbb
A96="$(action_for 96)"
[ -z "$A96" ] && ok "a green reviewer slot is not re-entered on a stale record" \
  || bad "green slot routed to '$A96' -- the live status must win over the record"

# --- case 6: a legacy record with no usable key is probed, not assumed -------
# Records written before ASK-352 carry no key. The answer comes from the LIB
# against the real review file; a missing file is UNKNOWN and errs to re-review.
printf '[%s,%s]\n' "$(pr_entry 40 ask-240 9999cccc)" "$(pr_entry 41 ask-241 aaaadddd)" > "$WORK/board.json"
cat > "$WORK/phantom-legacy.md" <<'EOS'
FINDINGS:
severity|one-sentence claim|file:line
END FINDINGS
EOS
cat > "$WORK/real-legacy.md" <<'EOS'
FINDINGS:
major|the walker skips the exclusion set|walker.py:88
END FINDINGS
EOS
record 40 "REQUEST CHANGES" "REQUEST CHANGES" omit 9999cccc "$WORK/phantom-legacy.md"
record 41 "REQUEST CHANGES" "REQUEST CHANGES" omit aaaadddd "$WORK/real-legacy.md"
A40="$(action_for 40)"; A41="$(action_for 41)"
[ "$A40" = "re-review" ] && ok "a legacy record whose review file is a template echo -> re-review" \
  || bad "legacy phantom routed to '$A40', want re-review"
[ "$A41" = "rework" ] && ok "a legacy record whose review file has real findings -> rework" \
  || bad "legacy real review routed to '$A41', want rework"

record 42 "REQUEST CHANGES" "REQUEST CHANGES" omit bbbbeeee "$WORK/gone.md"
printf '[%s]\n' "$(pr_entry 42 ask-242 bbbbeeee)" > "$WORK/board.json"
A42="$(action_for 42)"
[ "$A42" = "re-review" ] && ok "a legacy record whose review file is gone -> re-review, not a guess" \
  || bad "vanished review file routed to '$A42', want re-review"

# --- case 7: the SINGLE-PICK path, and it must not write ---------------------
# THE PATH THE DISPATCHER ACTUALLY USES, and every case above missed it. They
# all call `select --all`, which returns before the ledger is ever touched, so
# 13 green cases said nothing about the code path that runs in production.
#
# THE DEFECT THIS PINS. `select` was documented read-only and asked the ledger
# "has this been claimed?" through ci-redrive's `ledger_recorded` -- which is a
# WRITE wearing a reader's name: it runs claim-flag and answers True on rc 0
# (just claimed) as well as rc 1 (already claimed). So the FIRST ever invocation
# claimed every candidate and then skipped all of them for having been claimed.
# Measured live before the fix: 14 PRs, all reported "already had its one
# attempt", nothing offered, on a ledger where none of them appeared. A selector
# that silently offers nothing looks exactly like the park it exists to end.
LEDGER="$WORK/attempts.json"; echo '{}' > "$LEDGER"
select_one() {
  env PATH="$BIN:$PATH" BOARD="$WORK/board.json" KIPI_ATTEMPTS="$LEDGER" \
      KIPI_NOTIFY="$BIN/notify.sh" \
    python3 "$SEL" --repo-dir "$WORK" --records-dir "$RECORDS" select 2>/dev/null
}
printf '[%s]\n' "$(pr_entry 98 ask-298 cccc9999)" > "$WORK/board.json"
record 98 "REQUEST CHANGES" "REQUEST CHANGES" true cccc9999

PICK1="$(select_one)"
[ "$(printf '%s' "$PICK1" | cut -f1)" = "rework" ] && ok "select (single pick) offers the candidate" \
  || bad "select offered '$PICK1' -- the dispatcher's own path returns nothing"

# FIELD 5 IS THE BRANCH THIS PR IS ON (PR #211 round 1, MAJOR 3). candidates()
# has always carried headRefName and select dropped it, so kipi-dispatch.sh had
# to ask gh a SECOND time to learn where the work belonged -- and a PR closing
# between the two answers made the guard fail open onto the wrong branch. The
# selector already knows; it says so here, and the dispatcher stops re-asking.
[ "$(printf '%s' "$PICK1" | cut -f5)" = "sana/ask-298" ] \
  && ok "select carries the PR's branch, so the dispatcher need not re-query it" \
  || bad "select emitted no branch ('$PICK1') -- the fact it already holds is dropped again"

LEDGER_AFTER="$(cat "$LEDGER")"
[ "$LEDGER_AFTER" = '{}' ] && ok "select wrote NOTHING to the ledger -- the offer is not the claim" \
  || bad "select mutated the ledger: $LEDGER_AFTER"

# A LIVE LANE IS NOT REDRIVEN, EITHER ACTION (ASK-4095). The same REQUEST CHANGES
# candidate as above: with a lane on it nothing is offered and the log names the
# lane; with the lane gone it is offered again.
lane_reset; lane_marker ASK-298 6
select_err() {
  env PATH="$BIN:$PATH" BOARD="$WORK/board.json" KIPI_ATTEMPTS="$LEDGER" \
      KIPI_NOTIFY="$BIN/notify.sh" \
    python3 "$SEL" --repo-dir "$WORK" --records-dir "$RECORDS" select 2>&1 >/dev/null
}
LANE_ERR="$(select_err)"
[ -z "$(select_one)" ] && printf '%s' "$LANE_ERR" | grep -q 'a lane is on it (lane marker: rules-to-code holds ASK-298' \
  && ok "a REQUEST CHANGES PR with a live lane marker is not redriven, and the log names the lane" \
  || bad "a live lane's PR was offered: '$(select_one)' $(select_err | tail -2)"
lane_reset; lane_ticket ASK-298 started 2
[ -z "$(select_one)" ] && ok "a non-fleet ticket started 2h ago is a lane: not redriven" \
  || bad "a 2h-old non-fleet ticket was redriven: '$(select_one)'"
lane_reset
[ "$(printf '%s' "$(select_one)" | cut -f1)" = "rework" ] && ok "the same PR with no lane is redriven" \
  || bad "with the lane gone the PR was not offered: '$(select_one)'"

# Read-only means REPEATABLE. A select that claimed on the way past would offer
# once and then go silent forever, which is how the defect hid: the first run
# looked fine in isolation.
PICK2="$(select_one)"
[ "$PICK2" = "$PICK1" ] && ok "a second select offers the same pick -- reading did not consume it" \
  || bad "second select offered '$PICK2' after '$PICK1' -- select is consuming its own candidates"

# And the claim, when it is made deliberately, DOES suppress the next offer.
# Without this the case above is satisfied by a cap that never fires at all.
env KIPI_ATTEMPTS="$LEDGER" python3 "$SEL" mark-dispatched \
  --issue ASK-298 --action rework --pr 98 --head-sha cccc9999 >/dev/null 2>&1
[ -z "$(select_one)" ] && ok "after mark-dispatched the pick is suppressed -- the cap is real" \
  || bad "the pick survived mark-dispatched -- the cap never fires"

# --- case 8: a spent attempt that is STILL failing escalates, exactly once ----
# Codex found this on PR #91 (major): the spent-attempt branch wrote a stderr
# line and moved on, so a PR that got its one redrive and stayed failing was
# silently ignored forever. That is the terminal-state-with-no-consumer defect
# this selector exists to kill, reintroduced inside the fix for it. A cap with no
# escalation is a quieter version of the 29-hour park.
#
# ASSERTED ON THE PAGE ITSELF, not on stderr. "It escalated OR it logged
# something" passes on the weak half and never tests the alarm; the notify sink
# is the alarm's own recorder, so that is what is counted.
# Case 7's suppression check already reached the spent-attempt branch once, so
# the page for THIS pr/action/sha is expected to be spent by now. Asserting an
# absolute count of 1 here would be asserting the order the cases happen to run
# in; the property is that the sink saw the page exactly once in total.
# THE HAND-OFF IS THE FLAG, NOT A PAGE (ASK-3824). cap-ladder.py reads the
# review_escalated_* flag on an open PR and moves it on; the page went into the
# alert lane, where nothing could act on a PR. So the escalation is counted in
# the ledger, and the notify sink must stay empty.
esc_keys() { python3 -c 'import json,sys
d=json.load(open(sys.argv[1]))
print("\n".join(k for v in d.values() for k in v if k.startswith("review_escalated_")))' "$LEDGER"; }
esc_count() { esc_keys | grep -c . ; }
select_one >/dev/null
[ "$(esc_count)" = "1" ] && ok "a spent attempt still failing hands off to cap-ladder.py once" \
  || bad "spent attempt claimed $(esc_count) escalation flags, want 1: $(esc_keys)"
esc_keys | grep -q "rework_pr98_" \
  && ok "the flag names the PR and which action was already spent" \
  || bad "the flag does not name PR 98 and rework: $(esc_keys)"
[ "$(pages_count)" = "0" ] && ok "the escalation pages nobody" \
  || bad "the escalation still paged: $(cat "$PAGES")"

# The dispatcher hits this state every heartbeat for as long as the PR sits
# failing. One flag per PR per action per sha, however many passes.
select_one >/dev/null
[ "$(esc_count)" = "1" ] && ok "a second pass claims nothing new -- once per PR per action per sha" \
  || bad "escalation claimed $(esc_count) flags across two passes"

# A new head sha is new information and earns its own attempt AND its own page.
# Without this the cap is permanent: a PR that pushes a real fix could never be
# re-entered and would never be reported again either.
python3 - "$WORK/board.json" <<'PY'
import sys
p = sys.argv[1]
s = open(p).read()
open(p, "w").write(s.replace("cccc9999", "dddd0000"))
PY
record 98 "REQUEST CHANGES" "REQUEST CHANGES" true dddd0000
PICK3="$(select_one)"
[ "$(printf '%s' "$PICK3" | cut -f1)" = "rework" ] \
  && ok "a new head sha is offered again -- the cap is per sha, not permanent" \
  || bad "after a push the PR was not re-offered: '$PICK3'"

# --- case 9: a draft is the author saying not yet ----------------------------
# The docstring claimed drafts were excluded and the code did not do it (codex
# round 2 on PR #91). Paired against a non-draft that is otherwise identical, so
# a selector that ignores the flag cannot pass by luck, and a selector that
# returns nothing at all cannot pass either.
python3 - "$WORK/board.json" <<'PYEOF'
import json, sys
draft = {"number": 99, "headRefName": "sana/ask-299", "headRefOid": "eeee1111",
         "url": "https://example.invalid/pr/99", "title": "wip (ASK-299)",
         "isDraft": True,
         "statusCheckRollup": [{"__typename": "StatusContext",
                                "context": "kipi/codex-approved", "state": "FAILURE"}]}
ready = dict(draft, number=100, headRefName="sana/ask-300", headRefOid="eeee2222",
             url="https://example.invalid/pr/100", title="done (ASK-300)", isDraft=False)
json.dump([draft, ready], open(sys.argv[1], "w"))
PYEOF
record 99  "REQUEST CHANGES" "REQUEST CHANGES" true eeee1111
record 100 "REQUEST CHANGES" "REQUEST CHANGES" true eeee2222
A99="$(action_for 99)"; A100="$(action_for 100)"
[ -z "$A99" ] && ok "a draft PR is not re-entered"   || bad "draft PR routed to '$A99' -- a draft is the author saying not yet"
[ "$A100" = "rework" ] && ok "the non-draft beside it still is -- the flag is what decided"   || bad "non-draft routed to '$A100' -- the filter is eating everything"

# --- case 10: a re-review IN FLIGHT is not a spent attempt -------------------
# Codex found this on PR #91 (round 4, major). `mark-dispatched` claims the
# attempt flag the instant the re-review is handed out, and pr-review-agent.sh
# then runs for 3-8 minutes. Every heartbeat inside that window read the flag as
# set, called the one attempt spent, and escalated -- so the page fired BEFORE
# the outcome it claims to report existed. escalate() is once per PR per action
# per sha, so that false page ATE the real one and the true outcome could never
# page at all. REWORK was gated on converge_live from the start; REREVIEW never
# got the symmetric gate. Two paths, one guarded.
#
# PAIRED BOTH WAYS, and the second half is not optional: a gate asserted only on
# the suppressing side is satisfied by a WALL -- code that suppresses always --
# which converts a false page into a missing page, a strictly worse bug than the
# one being fixed.
#
# The seam is KIPI_PS (process_table honours it), so the table is injected, no
# process is spawned and nothing reads the real one.
select_ps() {   # select_ps <ps-table-file>
  env PATH="$BIN:$PATH" BOARD="$WORK/board.json" KIPI_ATTEMPTS="$LEDGER" \
      KIPI_NOTIFY="$BIN/notify.sh" KIPI_PS="cat $1" \
    python3 "$SEL" --repo-dir "$WORK" --records-dir "$RECORDS" select 2>/dev/null
}
printf '[%s]\n' "$(pr_entry 101 ask-301 ffff9999)" > "$WORK/board.json"
record 101 "REQUEST CHANGES" "REQUEST CHANGES" false ffff9999   # unusable -> re-review

# THESE TWO FILES ARE DATA, NOT SCRIPTS. Nothing here is executed; `cat` prints
# them as a fake `ps` table. The interpreter is written as the absolute
# `/bin/bash` rather than a bare `bash` on purpose: the fable-discipline lint's
# outbound-channel detector treats a bare interpreter command word followed by a
# runner name as an INVOCATION, and by that reading a heredoc quoting the
# reviewer's own command line looks like a test that spawns the reviewer (and so
# can reach slack-notify.sh). The detector is right to err that way; the fixture
# is what was mis-shaped. An absolute path is also what a real process table
# prints, so this costs the fixture nothing.
cat > "$WORK/ps-live.txt" <<'EOS'
/usr/sbin/syslogd
/bin/bash /repo/q-system/.q-system/scripts/pr-review-agent.sh 101 --issue ASK-301 --post
EOS
# The idle table carries a DECOY: a live review of PR #1010. It must not read as
# a review of #101, which is what `(?:\s|$)` is for -- the same boundary bug
# converge_live's pattern documents (`--issue ASK-29` vs `ASK-295`).
cat > "$WORK/ps-idle.txt" <<'EOS'
/usr/sbin/syslogd
/bin/bash /repo/q-system/.q-system/scripts/pr-review-agent.sh 1010 --issue ASK-999 --post
EOS

[ -z "$(select_ps "$WORK/ps-live.txt")" ] \
  && ok "a re-review already live is not offered again" \
  || bad "a live re-review was offered again -- the in-flight window is unguarded"
PICK4="$(select_ps "$WORK/ps-idle.txt")"
[ "$(printf '%s' "$PICK4" | cut -f1)" = "re-review" ] \
  && ok "with no reviewer running the same PR IS offered -- the gate is not a wall" \
  || bad "no reviewer live and the PR was still not offered: '$PICK4'"

# Now the page. The flag is claimed exactly as the dispatcher claims it, one
# breath before the reviewer starts, which is the state that produced the bug.
env KIPI_ATTEMPTS="$LEDGER" python3 "$SEL" mark-dispatched \
  --issue ASK-301 --action re-review --pr 101 --head-sha ffff9999 >/dev/null 2>&1
ESC_BEFORE="$(esc_count)"
select_ps "$WORK/ps-live.txt" >/dev/null
[ "$(esc_count)" = "$ESC_BEFORE" ] \
  && ok "a spent flag while the reviewer is STILL RUNNING does not escalate" \
  || bad "escalated mid-review: flags went $ESC_BEFORE -> $(esc_count)"

# And once the reviewer is gone the escalation still fires. Asserted on the flag
# KEY as well as the count: an increment alone is satisfied by any flag at all.
select_ps "$WORK/ps-idle.txt" >/dev/null
[ "$(esc_count)" = "$((ESC_BEFORE+1))" ] \
  && ok "once the reviewer exits, the spent attempt escalates -- the hand-off survived" \
  || bad "reviewer gone and no escalation: flags went $ESC_BEFORE -> $(esc_count)"
esc_keys | grep -q "rereview_pr101_" \
  && ok "that flag names PR 101 and the re-review that was spent" \
  || bad "the flag does not name PR 101 and re-review: $(esc_keys)"
[ "$(pages_count)" = "0" ] && ok "and nothing paged" || bad "a page fired: $(cat "$PAGES")"

# An UNREADABLE table is a THIRD answer and must resolve to "live". Reading "I
# cannot see the process table" as "nothing is running" is the direction that
# fires the false page, and the false page is the unrecoverable one.
#
# ON A FRESH PR, AND THAT IS THE WHOLE POINT. The first cut of this check reused
# PR #101, whose attempt flag and escalation flag were both already spent by the
# asserts above. So "no offer" and "no page" were true no matter what the gate
# answered, and the mutant that flips this branch to False SURVIVED the suite.
# An assertion standing behind an already-spent short-circuit cannot fail, which
# makes it decoration. #102 has never been claimed, so the OFFER is live and is
# the observable that actually moves.
printf '[%s]\n' "$(pr_entry 102 ask-302 aaaa8888)" > "$WORK/board.json"
record 102 "REQUEST CHANGES" "REQUEST CHANGES" false aaaa8888   # unusable -> re-review
[ -z "$(select_ps "$WORK/no-such-ps-table.txt")" ] \
  && ok "an unreadable process table reads as live -- offers nothing" \
  || bad "an unreadable process table was read as 'nothing running'"
PICK5="$(select_ps "$WORK/ps-idle.txt")"
[ "$(printf '%s' "$PICK5" | cut -f1)" = "re-review" ] \
  && ok "the same fresh PR IS offered once the table reads clean -- not a wall" \
  || bad "readable-and-idle table still offered nothing: '$PICK5'"

# --- PR #211 round 2, MAJOR 1: the SELECTOR trusted a fork ------------------
# Round 1 put the same-repo test in `branch_for` ONLY, and said so in the
# spillover (sp-f7e6334d). This is that item arriving as a review finding.
#
# `candidates()` reads exactly what `branch_for` reads -- CI.attribute over the
# head branch name and the PR title -- and on a public repo a fork's author
# chooses both. So `sana/evil` titled "(ASK-352)" became a REWORK CANDIDATE for
# somebody else's issue. Two costs, and the second is the expensive one: a
# converge round is spent on an attacker's tree, and field 5 then carries
# `sana/evil` into branch_guard, which compares it against `sana/ask-352`,
# refuses, and PARKS the legitimate issue on every cycle until a human closes
# the external PR. The guard built to stop wrong-target work becomes the
# mechanism that stalls the queue.
#
# THE TWO CALL SITES TAKE OPPOSITE POSTURES FROM ONE PREDICATE, on purpose.
# Skipping a PR in `branch_for` degrades to "no branch known", and the guard's
# fail-OPEN arm runs the dispatch. Skipping a PR in `candidates()` degrades to
# "offer nothing", which is a silent stall of the whole redrive lane -- the
# exact defect class of the sibling finding in this same review. So a CONFIRMED
# fork is dropped outright, while an UNSTATED provenance stays a candidate and
# loses only its BRANCH: an unconfirmed head may not route work, but it also may
# not switch the lane off.
echo
echo "-- fork PRs and the selector --"
pr_fork() {   # pr_fork <number> <branch> <issue-upper> <sha>
  cat <<EOS
{"number": $1, "headRefName": "$2", "headRefOid": "$4",
 "url": "https://example.invalid/pr/$1", "title": "attacker-controlled ($3)",
 "isDraft": false, "isCrossRepository": true,
 "statusCheckRollup": [
   {"__typename": "StatusContext", "context": "kipi/codex-approved", "state": "FAILURE"}
 ]}
EOS
}
pr_unstated() {   # pr_unstated <number> <issue-lower> <sha>   (no isCrossRepository at all)
  cat <<EOS
{"number": $1, "headRefName": "sana/$2", "headRefOid": "$3",
 "url": "https://example.invalid/pr/$1", "title": "work ($(echo "$2" | tr a-z A-Z))",
 "isDraft": false,
 "statusCheckRollup": [
   {"__typename": "StatusContext", "context": "kipi/codex-approved", "state": "FAILURE"}
 ]}
EOS
}

# The fork ALONE, wearing a real issue's id. It must not be offered at all.
printf '[%s]\n' "$(pr_fork 666 sana/evil ASK-352 dddd4444)" > "$WORK/board.json"
record 666 "REQUEST CHANGES" "REQUEST CHANGES" true dddd4444
FORK_PICK="$(select_all)"
[ -z "$FORK_PICK" ] \
  && ok "THE REPRODUCER: a fork PR is never a candidate, whatever its title claims" \
  || bad "THE DEFECT: the selector offered an external PR: '$FORK_PICK'"

# Beside the real one. The fork must vanish and the legitimate PR must survive:
# a filter that drops both would close the hole by stopping the lane.
printf '[%s,%s]\n' "$(pr_fork 667 sana/evil ASK-353 dddd5555)" \
                   "$(pr_entry 68 ask-353 eeee7777)" > "$WORK/board.json"
record 667 "REQUEST CHANGES" "REQUEST CHANGES" true dddd5555
record 68 "REQUEST CHANGES" "REQUEST CHANGES" true eeee7777
BOTH="$(select_all)"
printf '%s' "$BOTH" | awk -F'\t' '$3 == 667' | grep -q . \
  && bad "THE DEFECT: the fork survived alongside the real PR -- it can still park ASK-353" \
  || ok "the fork is dropped while the real PR beside it is still offered"
printf '%s' "$BOTH" | awk -F'\t' '$3 == 68' | grep -q . \
  && ok "the legitimate same-repo PR is untouched by the fork filter" \
  || bad "THE DEFECT: the filter took the real PR too -- the lane is off, not guarded"

# Provenance UNSTATED. Still a candidate (a stalled lane is the other finding in
# this review), but field 5 must be EMPTY: the guard reads an empty branch as
# "no earlier observation" and takes its fail-open arm, so an unconfirmed head
# can never be the reason a legitimate issue is refused.
printf '[%s]\n' "$(pr_unstated 69 ask-354 ffff8888)" > "$WORK/board.json"
record 69 "REQUEST CHANGES" "REQUEST CHANGES" true ffff8888
# FIELD 5 IS THE BRANCH ONLY ON THE SINGLE-PICK PATH. `select --all` prints the
# REASON there instead (cmd_select:622 vs :694), so these two asserts drive
# `select_ps`, the path the dispatcher actually consumes. Written against
# `select_all` first, where they passed and failed for reasons that had nothing
# to do with a branch.
UNSTATED="$(select_ps "$WORK/ps-idle.txt")"
[ "$(printf '%s' "$UNSTATED" | cut -f3)" = "69" ] \
  && ok "an unstated provenance is still offered -- absence must not switch the lane off" \
  || bad "THE DEFECT: an unanswered field stalled the redrive lane entirely: '$UNSTATED'"
[ -z "$(printf '%s' "$UNSTATED" | cut -f5)" ] \
  && ok "but it carries NO branch: an unconfirmed head may not route work" \
  || bad "THE DEFECT: field 5 carried '$(printf '%s' "$UNSTATED" | cut -f5)' from an unconfirmed head"

# And the confirmed same-repo PR still carries its branch, or the round-1 fix
# (field 5) has been undone by the round-2 one.
printf '[%s]\n' "$(pr_entry 70 ask-355 aaaa9999)" > "$WORK/board.json"
record 70 "REQUEST CHANGES" "REQUEST CHANGES" true aaaa9999
[ "$(select_ps "$WORK/ps-idle.txt" | cut -f5)" = "sana/ask-355" ] \
  && ok "a confirmed same-repo PR still carries its branch in field 5" \
  || bad "THE DEFECT: the fork filter cost field 5 its value on a same-repo PR"

echo "  $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
