#!/usr/bin/env bash
# Pairs with receipts-ledger-check.py (the content gate on the one .jsonl that
# blocked-paths lets through).
#
# Why this test exists: the by-path exception in lefthook.yml is PERMANENT, and
# its original justification was a human reading the file once. A one-time read
# defending a permanent path is prompt-only enforcement. The checker replaces
# that read -- and this file is what proves the checker actually refuses, since
# an unenforcing gate looks identical to a passing one.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
CHECK="$ROOT/q-system/.q-system/scripts/receipts-ledger-check.py"
LEDGER=".prd-os/receipts.jsonl"

PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }

WORK="$(mktemp -d)"
mkdir -p "$WORK/.prd-os"
cd "$WORK"
git init -q .
git config user.email t@t.t
git config user.name t

stage() { printf '%s\n' "$1" > "$LEDGER"; git add -f "$LEDGER" >/dev/null 2>&1; }
allows() { python3 "$CHECK" >/dev/null 2>&1; }

VALID='{"issue_id":"fcu-dry-run-final-state","prd_id":"prd-fail-closed-fleet-updater","finding_id":"finding-3","closed_at":"2026-07-26T00:00:00Z","commit_sha":"deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"}'

# --- the real producer's output must pass ----------------------------------
stage "$VALID"
allows || fail "a well-formed receipt was refused (false positive)"
ok "a well-formed receipt passes"

NESTED='{"issue_id":"x","prd_id":"p","finding_id":"finding-1","closed_at":"2026-07-26T00:00:00Z","receipts":{"findings_triaged":"2026-05-14T16:19:13Z","reviewed":"2026-05-14T16:19:13Z","verified":"2026-05-14T16:19:13Z"}}'
stage "$NESTED"
allows || fail "the nested receipts shape was refused"
ok "the nested receipts shape passes"

# --- ASK-1814: the prd_id prd_split.py --from-linear writes, and close copies ---
LINEAR='{"issue_id":"ASK-1808","prd_id":"linear:ASK-1808","finding_id":"linear-dor","closed_at":"2026-09-19T00:01:20Z","commit_sha":"3ff7154ab315eeecf864428f03ec01d474251cc5"}'
stage "$LINEAR"
allows || fail "a Linear-split issue's receipt was refused (prd_id linear:ASK-n)"
ok "a Linear-split receipt passes"

# --- ASK-1968: finding_class, copied at close from the finding it closes ---
CLASSED='{"issue_id":"x","prd_id":"p","finding_id":"finding-1","closed_at":"2026-07-26T00:00:00Z","finding_class":"wiring"}'
stage "$CLASSED"
allows || fail "a receipt carrying a listed finding_class was refused"
ok "a receipt with finding_class=wiring passes"

# --- and the real committed ledger must pass, or the gate is unshippable ---
if [ -f "$ROOT/$LEDGER" ]; then
  cp "$ROOT/$LEDGER" "$LEDGER"
  git add -f "$LEDGER" >/dev/null 2>&1
  allows || fail "the repo's REAL ledger fails its own gate; the gate cannot ship"
  ok "the repo's real committed ledger passes"
fi

# --- negative self-test: what must never reach a public repo ---------------
# A gate is judged by what it refuses. Each of these is a shape that would put
# identifying content into a public repo through the one exempted path.
i=0
while IFS='|' read -r label payload; do
  [ -n "$label" ] || continue
  stage "$payload"
  if allows; then fail "LEAKED THROUGH: $label -- $payload"; fi
  i=$((i + 1))
done <<'CASES'
free-text field|{"issue_id":"x","notes":"call Acme Corp about pricing"}
a home path as an id|{"issue_id":"/Users/someone/projects/consulting","closed_at":"2026-07-26T00:00:00Z"}
an email address|{"issue_id":"a","prd_id":"contact@example.com"}
whitespace inside an id|{"issue_id":"Acme Corp deal","closed_at":"2026-07-26T00:00:00Z"}
an unknown key|{"issue_id":"x","client_name":"acme"}
an unknown nested receipts key|{"issue_id":"x","receipts":{"invoiced":"2026-01-01T00:00:00Z"}}
a non-ISO timestamp|{"issue_id":"x","closed_at":"last Tuesday"}
a non-hex commit sha|{"issue_id":"x","commit_sha":"not-a-sha-at-all"}
a non-string value|{"issue_id":"x","closed_at":12345}
a JSON array instead of an object|["issue_id","x"]
a merge conflict marker|<<<<<<< HEAD
linear: with free text after it|{"issue_id":"x","prd_id":"linear:call-acme-about-pricing"}
linear: with a lowercase key|{"issue_id":"x","prd_id":"linear:ask-1"}
linear: with no key|{"issue_id":"x","prd_id":"linear:-1"}
linear: with no number|{"issue_id":"x","prd_id":"linear:ASK-"}
linear: form on a key other than prd_id|{"issue_id":"linear:ASK-1","prd_id":"p"}
a different scheme|{"issue_id":"x","prd_id":"jira:ASK-1"}
linear: with a trailing suffix|{"issue_id":"x","prd_id":"linear:ASK-1-acme"}
linear: with a team key longer than the producer allows|{"issue_id":"x","prd_id":"linear:ACMECORPPRICINGDEAL-1"}
a Linear URL instead of the id|{"issue_id":"x","prd_id":"https://linear.app/ask-consulting/issue/ASK-1"}
finding_class as free text|{"issue_id":"x","finding_class":"some free text"}
finding_class off the fixed list|{"issue_id":"x","finding_class":"bogus"}
an over-long value|{"issue_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
CASES
ok "$i leak shapes all blocked"

# --- ASK-7020: runtime_receipt, which prd_runner writes on a runtime-control close ---
# Since ASK-3827 (2026-11-06) a close can carry a nested runtime_receipt. Main has held
# one since 2026-11-09, yet this gate refused the key, so merging origin/main into any
# older branch was refused (PR #345). This is that live record, byte for byte.
RT='{"closed_at": "2026-11-09T20:38:24Z", "commit_sha": "6d6a158cf81f98ae9f83443690397b5d6c4c337d", "finding_id": "finding-5", "findings_triaged_at": "2026-11-09T20:38:22Z", "issue_id": "vg-k1a-guard-contract", "prd_id": "prd-voicegate-skeleton-2026-11-09", "reviewed_at": "2026-11-09T20:38:04Z", "runtime_receipt": {"claim_terms": ["guard"], "command": "bash q-system/.q-system/scripts/test/test-settings-merge.sh", "exit_code": 0, "path": ".prd-os/reviews/vg-k1a-runtime-receipt.json", "ran_at": "2026-11-09T20:38:16+00:00", "sha256": "00cc771efb68918c3f9a18ad0b00e7a0a555f742b5bc2b761159943d026c20c7"}, "verified_at": "2026-11-09T20:36:19Z"}'
stage "$RT"
allows || fail "main's live runtime_receipt record was refused (ASK-7020)"
ok "a receipt carrying runtime_receipt passes"
RT_NULL_EXIT="${RT/\"exit_code\": 0/\"exit_code\": null}"
stage "$RT_NULL_EXIT"
allows || fail "a runtime_receipt with exit_code null (the producer allows it) was refused"
ok "a runtime_receipt with exit_code null passes"

# The receipt holds a shell command and a path, so slug-only cannot apply to it. It is
# held to the gate-command rules instead, and each of these must still be refused.
RTP='"claim_terms":["guard"],"exit_code":0,"ran_at":"2026-11-09T20:38:16+00:00","sha256":"00cc771efb68918c3f9a18ad0b00e7a0a555f742b5bc2b761159943d026c20c7"'
i=0
while IFS='|' read -r label payload; do
  [ -n "$label" ] || continue
  stage "$payload"
  if allows; then fail "RUNTIME RECEIPT LEAKED THROUGH: $label -- $payload"; fi
  i=$((i + 1))
done <<CASES
an unknown runtime_receipt key|{"issue_id":"x","runtime_receipt":{$RTP,"command":"bash t.sh","path":"r.json","client":"acme"}}
the receipt's output pasted in|{"issue_id":"x","runtime_receipt":{$RTP,"command":"bash t.sh","path":"r.json","output":"Acme Corp invoice sent"}}
a home path in the command|{"issue_id":"x","runtime_receipt":{$RTP,"command":"python3 /Users/someone/projects/consulting/x.py","path":"r.json"}}
a tilde path in the command|{"issue_id":"x","runtime_receipt":{$RTP,"command":"bash ~/projects/x.sh","path":"r.json"}}
an address in the command|{"issue_id":"x","runtime_receipt":{$RTP,"command":"mail someone@example.com","path":"r.json"}}
a multi-line command|{"issue_id":"x","runtime_receipt":{$RTP,"command":"bash t.sh\\ncall acme","path":"r.json"}}
an absolute receipt path|{"issue_id":"x","runtime_receipt":{$RTP,"command":"bash t.sh","path":"/Users/someone/r.json"}}
a receipt path with whitespace|{"issue_id":"x","runtime_receipt":{$RTP,"command":"bash t.sh","path":"Acme deal/r.json"}}
free text in claim_terms|{"issue_id":"x","runtime_receipt":{"claim_terms":["call acme"],"exit_code":0,"ran_at":"2026-11-09T20:38:16+00:00","sha256":"00cc771efb68918c3f9a18ad0b00e7a0a555f742b5bc2b761159943d026c20c7","command":"bash t.sh","path":"r.json"}}
claim_terms not a list|{"issue_id":"x","runtime_receipt":{"claim_terms":"guard","exit_code":0,"ran_at":"2026-11-09T20:38:16+00:00","sha256":"00cc771efb68918c3f9a18ad0b00e7a0a555f742b5bc2b761159943d026c20c7","command":"bash t.sh","path":"r.json"}}
a string exit_code|{"issue_id":"x","runtime_receipt":{"claim_terms":["guard"],"exit_code":"acme","ran_at":"2026-11-09T20:38:16+00:00","sha256":"00cc771efb68918c3f9a18ad0b00e7a0a555f742b5bc2b761159943d026c20c7","command":"bash t.sh","path":"r.json"}}
a non-hex sha256|{"issue_id":"x","runtime_receipt":{"claim_terms":["guard"],"exit_code":0,"ran_at":"2026-11-09T20:38:16+00:00","sha256":"call-acme","command":"bash t.sh","path":"r.json"}}
a non-ISO ran_at|{"issue_id":"x","runtime_receipt":{"claim_terms":["guard"],"exit_code":0,"ran_at":"last Tuesday","sha256":"00cc771efb68918c3f9a18ad0b00e7a0a555f742b5bc2b761159943d026c20c7","command":"bash t.sh","path":"r.json"}}
runtime_receipt as free text|{"issue_id":"x","runtime_receipt":"ran it, call acme"}
CASES
ok "$i runtime_receipt leak shapes all blocked"

# --- ASK-3829: ran_evidence, which issue_runner writes when the run step passed ---------
# Built by the producer's own _public_ran, so a key added there fails here and not at a close.
RAN=$(python3 - "$ROOT/plugins/kipi-dsse/scripts" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[1])
import issue_runner
row = issue_runner._public_ran({
    "command": "python3 plugins/kipi-dsse/scripts/road_walk.py --repo o/n --pr 7 --ticket ASK-1",
    "exit_code": 0, "output_sha256": "0" * 64, "output_path": "/Users/x/out.log",
    "checkout": "/Users/x/.local/state/kipi/jobs/com.kipi.dispatch/kipi-system",
    "checkout_head": "a" * 40, "repo": "o/n", "pr": 7, "merge_commit": "b" * 40,
    "issue_head": "c" * 40, "ran_at": "2026-12-23T01:00:00Z"})
print(json.dumps({"issue_id": "x", "reopened_from": "a" * 40, "ran_evidence": row}))
PY
)
stage "$RAN"
allows || fail "the runner's own ran_evidence row was refused (ASK-3829)"
ok "a receipt carrying ran_evidence passes"
i=0
while IFS='|' read -r label py; do
  [ -n "$label" ] || continue
  stage "$(printf '%s' "$RAN" | python3 -c "import json,sys; r=json.load(sys.stdin); e=r['ran_evidence']; $py; print(json.dumps(r))")"
  allows && fail "ran_evidence with $label was allowed"
  i=$((i + 1))
done <<'CASES'
the absolute checkout|e['checkout']='/Users/someone/kipi-system'
the output path|e['output_path']='runs/out.log'
the output pasted in|e['output']='Acme Corp invoice sent'
a home path in the command|e['command']='python3 /Users/someone/x.py'
a missing hash|e.pop('output_sha256')
a short merge commit|e['merge_commit']='abc123'
a string exit code|e['exit_code']='zero'
free text for the run time|e['ran_at']='last Tuesday'
free text in place of the object|r['ran_evidence']='ran it, call acme'
free text for the reopened commit|r['reopened_from']='acme'
CASES
ok "$i ran_evidence leak shapes all blocked"

# --- ASK-7719: repeats, where the ticket's repeats ran. A receipt a real close wrote is held
# by test_ticket_passes.py; here, what must not get through beside it. ---
REP='{"issue_id":"x","repeats_at":"2026-12-24T01:00:00Z","repeats":{"where":"github","run_id":7,"commit":"'$(printf 'a%.0s' {1..40})'","tree":"'$(printf 'b%.0s' {1..40})'","n":2,"counts":[{"ran":3,"skipped":null}]}}'
stage "$REP"
allows || fail "a repeats row was refused (ASK-7719)"
i=0
while IFS='|' read -r label py; do
  [ -n "$label" ] || continue
  stage "$(printf '%s' "$REP" | python3 -c "import json,sys; r=json.load(sys.stdin); e=r['repeats']; $py; print(json.dumps(r))")"
  allows && fail "repeats with $label was allowed"
  i=$((i + 1))
done <<'CASES'
free text in place of the object|r['repeats']='ran it, call acme'
a place that is neither|r['repeats']={'where':'Acme office','n':2,'seconds':9,'why':'here'}
the command pasted in|e['checks']='python3 acme.py'
no run|del e['run_id']
a typed run|e['run_id']='acme'
a typed commit|e['commit']='acme'
a count that is text|e['counts']=[{'ran':'acme','skipped':0}]
a count with a name in it|e['counts']=[{'ran':1,'skipped':0,'acme':3}]
a typed reason|r['repeats']={'where':'mac','n':2,'seconds':9,'why':'waiting on acme'}
CASES
ok "$i repeats leak shapes all blocked"

# --- ASK-4947: a close before the merge says that its run step is still owed, in one word ----
stage '{"issue_id": "ASK-4947", "after_the_merge": "pending"}'
allows || fail "after_the_merge: pending was refused"
for v in '"done"' '"pending, see Acme Corp"' 'true' '["pending"]' 'null'; do
  stage "{\"issue_id\": \"ASK-4947\", \"after_the_merge\": $v}"
  allows && fail "after_the_merge: $v was allowed"
done
ok "after_the_merge takes the word pending and nothing else"

# --- ASK-3829: receipt fragments, one new file per close ----------------------
# Every close now writes its receipt as a fragment (GitHub ignores merge=union, so
# parallel closes conflicted on the one ledger). Same public repo, same content rule,
# and lefthook's blocked-paths admits exactly the name the writer gives.
git rm -q --cached "$LEDGER" >/dev/null 2>&1 || true
rm -f "$LEDGER"
FRAGS=".prd-os/receipts.d"
# Through the real chokepoint, so a writer/gate drift on the name fails here.
frag_write() {
  python3 - "$ROOT/plugins/prd-os/scripts" "$1" "${2:-receipt}" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import ledger_fragments
print(ledger_fragments.append_line(".prd-os/receipts.jsonl", sys.argv[2], kind=sys.argv[3]))
PY
}
# Raw bytes under a writer-shaped name; the name hash is of the bytes unless $2 overrides it.
frag_raw() {
  python3 - "$1" "${2:-}" <<'PY'
import hashlib, pathlib, sys
data = sys.argv[1].encode().decode("unicode_escape").encode()
sha = sys.argv[2] or hashlib.sha256(data).hexdigest()[:16]
p = pathlib.Path(".prd-os/receipts.d") / f"20261106T000000000000Z-receipt-{sha}.jsonl"
p.parent.mkdir(parents=True, exist_ok=True)
p.write_bytes(data)
print(p)
PY
}
unstage_frags() { git rm -r -q --cached "$FRAGS" >/dev/null 2>&1 || true; rm -f "$FRAGS"/*.jsonl; }
# The pattern moved out of lefthook.yml into one script that lefthook and CI both run
# (ASK-6259); this calls it the way lefthook does. Exit 1 is "blocked", 2 is an error.
BLOCKED_CHECK="$ROOT/q-system/.q-system/scripts/blocked-paths-check.sh"
[ -f "$BLOCKED_CHECK" ] || fail "could not find blocked-paths-check.sh to test"
blocked_by_lefthook() {
  local rc=0
  bash "$BLOCKED_CHECK" --staged >/dev/null 2>&1 || rc=$?
  [ "$rc" -eq 2 ] && fail "blocked-paths-check.sh errored (rc 2)"
  [ "$rc" -eq 1 ]
}

F="$(frag_write "$VALID")"
git add -f "$F"
allows || fail "a well-formed receipt fragment from the real writer was refused"
ok "a well-formed receipt fragment passes"
blocked_by_lefthook && fail "lefthook blocked-paths refused the writer's own fragment name: $F"
ok "lefthook blocked-paths admits the writer's fragment name"
unstage_frags

mkdir -p "$FRAGS"; printf '%s\n' "$VALID" > "$FRAGS/notes.jsonl"; git add -f "$FRAGS/notes.jsonl"
blocked_by_lefthook || fail "lefthook blocked-paths admitted a hand-named .jsonl under receipts.d"
allows && fail "the gate admitted a hand-named fragment"
ok "a hand-named fragment is refused by both lefthook and the gate"
unstage_frags

mkdir -p "$FRAGS/nested"
printf '%s\n' "$VALID" > "$FRAGS/nested/20261106T000000000000Z-receipt-0123456789abcdef.jsonl"
git add -f "$FRAGS/nested"
blocked_by_lefthook || fail "lefthook blocked-paths admitted a nested path under receipts.d"
allows && fail "the gate admitted a nested fragment path"
git rm -r -q --cached "$FRAGS/nested" >/dev/null 2>&1
rm -f "$FRAGS"/nested/*.jsonl
rmdir "$FRAGS/nested"
ok "a nested fragment path is refused by both"

while IFS='|' read -r label payload hash; do
  [ -n "$label" ] || continue
  F="$(frag_raw "$payload" "$hash")"; git add -f "$F"
  if allows; then fail "FRAGMENT LEAKED THROUGH: $label"; fi
  unstage_frags
done <<CASES
two records in one fragment|$VALID\n$VALID\n|
an empty fragment||
free text in a fragment|{"issue_id":"x","notes":"call Acme Corp about pricing"}\n|
a name hash that does not match the bytes|$VALID\n|0123456789abcdef
CASES
ok "fragment shapes refused: two records, empty, free text, edited bytes"

F="$(frag_write '{"issue_id":"x","notes":"call Acme Corp about pricing"}')"; git add -f "$F"
allows && fail "a free-text receipt written through the real writer passed the gate"
unstage_frags
F="$(frag_write "$VALID" gate)"; git add -f "$F"
allows && fail "a gate row filed under receipts.d passed the gate"
unstage_frags
ok "the gate refuses what the writer would accept but the ledger must not hold"

F="$(frag_write "$VALID")"; git add -f "$F"; git commit -q -m "one receipt" >/dev/null
printf '%s\n' '{"issue_id":"y","closed_at":"2026-07-26T00:00:00Z"}' > "$F"; git add -f "$F"
allows && fail "an edited (already committed) fragment passed the gate"
git reset -q HEAD -- "$F"
git checkout -q -- "$F"
ok "a committed fragment cannot be edited in a later commit"
# A rename keeps the bytes and the hash, so only write-once catches it, and it would
# move the receipt in the fold order (the timestamp is the sort key).
MOVED="$FRAGS/19990101T000000000000Z-receipt-${F##*-receipt-}"
git mv "$F" "$MOVED"
allows && fail "a renamed (re-timestamped) fragment passed the gate"
git mv "$MOVED" "$F"
ok "a committed fragment cannot be renamed to another valid name"

# --- ASK-6961: gate fragments, committed so the PR carries a worktree's gate ---
# A gate row holds a shell command, so it cannot be held to "slugs only". It is held
# to: the writer's exact name, write-once, one record, the producer's keys, and a
# command with no absolute or home path and no address (the repo is PUBLIC).
GFRAGS=".prd-os/gates.d"
GVALID='{"gate_id":"ASK-6961-0a1b2c3d","prd_id":"linear:ASK-6961","issue_id":"ASK-6961","command":"python3 -m pytest -q plugins/prd-os/tests/test_gates_ledger_worktree.py","registered_at":"2026-12-13T00:00:00Z","lifecycle":"regression","protects":"A worktree gate reaches main only at merge"}'
gfrag_write() {
  python3 - "$ROOT/plugins/prd-os/scripts" "$1" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import ledger_fragments
print(ledger_fragments.append_line(".prd-os/gates.jsonl", sys.argv[2], kind="gate"))
PY
}
unstage_gfrags() { git rm -r -q --cached "$GFRAGS" >/dev/null 2>&1 || true; rm -rf "$GFRAGS"; }
F="$(gfrag_write "$GVALID")"; git add "$F"
allows || fail "a well-formed gate fragment from the real writer was refused"
blocked_by_lefthook && fail "lefthook blocked-paths refused the writer's gate fragment name: $F"
ok "a well-formed gate fragment passes the gate and lefthook"
unstage_gfrags
LEGACY_GATE='{"gate_id":"g1","prd_id":"p","issue_id":"i","command":"true","registered_at":"2026-08-01T00:00:00Z"}'
F="$(gfrag_write "$LEGACY_GATE")"; git add "$F"
allows || fail "a gate row without lifecycle (93 of 112 live rows) was refused"
unstage_gfrags
ok "a gate row without lifecycle passes"
F="$(gfrag_write '{"gate_id":"g1","prd_id":"plan:skillsui-gap-fill-2026-07-02","issue_id":"i","command":"true","registered_at":"2026-08-01T00:00:00Z"}')"; git add "$F"
allows || fail "a gate row with prd_id plan:<slug> (4 live rows) was refused"
unstage_gfrags
ok "a gate row with prd_id plan:<slug> passes"
F="$(gfrag_write '{"gate_id":"g1","prd_id":"p","issue_id":"i","command":"true","registered_at":"2026-08-01T00:00:00Z","protects":"/design-chain takes a lane; @cos reads ~/.config"}')"; git add "$F"
allows || fail "a real-shaped issue title in protects was refused (the spec already publishes it)"
unstage_gfrags
ok "protects carries an issue title as written"
F="$(gfrag_write '{"gate_id":"g1","prd_id":"p","issue_id":"i","command":"true","registered_at":"2026-08-01T00:00:00Z","protects":"line one\nline two"}')"; git add "$F"
allows && fail "a multi-line protects passed"
unstage_gfrags
ok "a multi-line protects is refused"
F="$(gfrag_write '{"gate_id":"g1","prd_id":"plan:call acme","issue_id":"i","command":"true","registered_at":"2026-08-01T00:00:00Z"}')"; git add "$F"
allows && fail "plan: with free text after it passed"
unstage_gfrags
ok "plan: with free text after it is refused"

mkdir -p "$GFRAGS"; printf '%s\n' "$GVALID" > "$GFRAGS/notes.jsonl"; git add "$GFRAGS/notes.jsonl"
blocked_by_lefthook || fail "lefthook blocked-paths admitted a hand-named .jsonl under gates.d"
allows && fail "the gate admitted a hand-named gate fragment"
unstage_gfrags
ok "a hand-named gate fragment is refused by both"

i=0
while IFS='|' read -r label payload; do
  [ -n "$label" ] || continue
  F="$(gfrag_write "$payload")"; git add -f "$F"
  if allows; then fail "GATE FRAGMENT LEAKED THROUGH: $label -- $payload"; fi
  unstage_gfrags
  i=$((i + 1))
done <<'CASES'
a home path in the command|{"gate_id":"g","prd_id":"p","issue_id":"i","command":"python3 /Users/someone/projects/consulting/x.py","registered_at":"2026-12-13T00:00:00Z"}
a tilde path in the command|{"gate_id":"g","prd_id":"p","issue_id":"i","command":"bash ~/projects/x.sh","registered_at":"2026-12-13T00:00:00Z"}
a tmp path in the command|{"gate_id":"g","prd_id":"p","issue_id":"i","command":"test -f /private/tmp/x","registered_at":"2026-12-13T00:00:00Z"}
an address in the command|{"gate_id":"g","prd_id":"p","issue_id":"i","command":"mail someone@example.com","registered_at":"2026-12-13T00:00:00Z"}
an unknown key|{"gate_id":"g","prd_id":"p","issue_id":"i","command":"true","registered_at":"2026-12-13T00:00:00Z","client":"acme"}
a non-ISO registered_at|{"gate_id":"g","prd_id":"p","issue_id":"i","command":"true","registered_at":"yesterday"}
a lifecycle off the list|{"gate_id":"g","prd_id":"p","issue_id":"i","command":"true","registered_at":"2026-12-13T00:00:00Z","lifecycle":"forever"}
whitespace in an id|{"gate_id":"Acme deal","prd_id":"p","issue_id":"i","command":"true","registered_at":"2026-12-13T00:00:00Z"}
a missing command|{"gate_id":"g","prd_id":"p","issue_id":"i","registered_at":"2026-12-13T00:00:00Z"}
a receipt row filed under gates.d|{"issue_id":"x","prd_id":"p","finding_id":"finding-1","closed_at":"2026-07-26T00:00:00Z"}
CASES
ok "$i gate fragment leak shapes all blocked"

F="$(gfrag_write "$GVALID")"; git add "$F"; git commit -q -m "one gate" >/dev/null
printf '%s\n' "$LEGACY_GATE" > "$F"; git add "$F"
allows && fail "an edited (already committed) gate fragment passed the gate"
git reset -q HEAD -- "$F"
git checkout -q -- "$F"
ok "a committed gate fragment cannot be edited in a later commit"

# --- the gate is a no-op when the ledger is not in the commit --------------
git rm -q --cached "$LEDGER" >/dev/null 2>&1 || true
printf 'unrelated\n' > other.txt
git add other.txt
allows || fail "the gate fired on a commit that does not touch the ledger"
ok "the gate is a no-op when the ledger is not staged"

echo "PASS: receipts-ledger-check ($PASS checks)"
