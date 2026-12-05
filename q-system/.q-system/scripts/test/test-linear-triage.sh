#!/usr/bin/env bash
# Pairs with linear-triage.py. Asserts the DETERMINISTIC slice only: the parts
# that are code, not judgement. Whether the model picks a good bucket is not
# testable here and is not claimed to be -- what IS testable is that a verdict
# contradicting disk evidence never reaches a permanent Linear object.
#
# No network. Every case drives the pure functions directly.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TRIAGE="$HERE/../linear-triage.py"
PASS=0; FAIL=0

check() {  # check <name> <expected> <actual>
  if [ "$2" = "$3" ]; then PASS=$((PASS+1)); echo "  ok   $1"
  else FAIL=$((FAIL+1)); echo "  FAIL $1: expected [$2] got [$3]"; fi
}

run() { python3 - "$TRIAGE" "$@" <<'PY'
import importlib.util, json, sys, pathlib
spec = importlib.util.spec_from_file_location("t", sys.argv[1])
t = importlib.util.module_from_spec(spec); spec.loader.exec_module(t)
print(json.dumps(eval(sys.argv[-1], {"t": t, "json": json})))
PY
}

echo "== enforce_flags: the override that makes the prompt rule real =="

# THE CORE CASE. Without enforce_flags this returns "do-now" and the worker gets
# handed an issue it can never finish -- the 13-of-56 shape measured 2026-07-27.
check "do-now + no-Files-line -> needs-scope" '"needs-scope"' \
  "$(run '' 't.enforce_flags({"id":"ASK-1","category":"do-now","why":"looks ready","action":"go"},["no-Files-line"])["category"]')"

check "do-now + all-paths-outside-repo -> needs-scope" '"needs-scope"' \
  "$(run '' 't.enforce_flags({"id":"ASK-1","category":"do-now","why":"w","action":"a"},["all-paths-outside-repo"])["category"]')"

# The original verdict must survive, or miscalibration becomes invisible.
check "override records what it overrode" '"do-now"' \
  "$(run '' 't.enforce_flags({"id":"ASK-1","category":"do-now","why":"w","action":"a"},["no-Files-line"])["overridden_from"]')"

check "override keeps the original reasoning in why" 'true' \
  "$(run '' '"Original triage read: w" in t.enforce_flags({"id":"ASK-1","category":"do-now","why":"w","action":"a"},["no-Files-line"])["why"]')"

# Must NOT fire otherwise, or every issue collapses to needs-scope and the pass
# is worthless.
check "do-now with clean flags is untouched" '"do-now"' \
  "$(run '' 't.enforce_flags({"id":"ASK-1","category":"do-now","why":"w","action":"a"},["never-commented-on"])["category"]')"

check "non-do-now verdicts are never rewritten" '"not-planned"' \
  "$(run '' 't.enforce_flags({"id":"ASK-1","category":"not-planned","why":"superseded","action":"none"},["no-Files-line"])["category"]')"

check "enforce_flags does not mutate its input" '"do-now"' \
  "$(run '' '(lambda v: (t.enforce_flags(v,["no-Files-line"]), v["category"])[1])({"id":"ASK-1","category":"do-now","why":"w","action":"a"})')"

echo "== disk_evidence: facts, not guesses =="

check "an out-of-repo path is not called MISSING" '"out-of-repo"' \
  "$(run '' 't.disk_evidence({"description":"see `~/Library/LaunchAgents/com.x.plist`"})[0]["state"]')"

check "a real repo path reads exists" '"exists"' \
  "$(run '' 't.disk_evidence({"description":"see `q-system/.q-system/scripts/linear-triage.py`"})[0]["state"]')"

check "a bogus repo path reads MISSING" '"MISSING"' \
  "$(run '' 't.disk_evidence({"description":"see `q-system/nope-does-not-exist.py`"})[0]["state"]')"

echo "== structural_flags =="

check "missing Files: line is flagged" 'true' \
  "$(run '' '"no-Files-line" in t.structural_flags({"description":"## Definition of Ready\nstuff","comments":{"nodes":[{"id":"c"}]}},[])')"

check "machine-filed issues carry their producer" 'true' \
  "$(run '' 'any(f.startswith("machine-filed-by:job-migration") for f in t.structural_flags({"description":"<!-- kipi-key: job-migration/x -->","comments":{"nodes":[{"id":"c"}]}},[]))')"

echo "== idempotency: a second pass must not stack comments =="

check "finds its own marker in existing comments" '"c9"' \
  "$(run '' 't.existing_verdict_comment({"comments":{"nodes":[{"id":"c1","body":"unrelated"},{"id":"c9","body":t.MARKER+"\nold verdict","user":{"id":"me"}}]}},"me")')"

check "returns None when it has never commented" 'null' \
  "$(run '' 't.existing_verdict_comment({"comments":{"nodes":[{"id":"c1","body":"unrelated"}]}},"me")')"

check "an override is visible in the comment body" 'true' \
  "$(run '' '"Downgraded from" in t.comment_body({"id":"A","category":"needs-scope","why":"w","action":"a","overridden_from":"do-now"})')"

echo "== in-flight PRs: triage must not judge work that is already moving =="

# THE CORE CASE (sp-d901c01e). Measured 2026-07-27: the dry pass judged ASK-210
# `needs-scope` -- "add a **Files:** line, then re-triage" -- while PR #23 was
# open with that exact diff already written. The advice was not merely useless,
# it was wrong: acting on it would have edited an issue whose work was done.
# Triage decides what to do with UNTOUCHED backlog; an issue in the loop already
# has an owner (converge/review), so it is not this pass's call to make.
check "an open PR on sana/ask-210 claims ASK-210" '23' \
  "$(run '' 't.open_pr_by_issue([{"number":23,"headRefName":"sana/ask-210"}])["ASK-210"]')"

check "a branch with no issue id claims nothing" '{}' \
  "$(run '' 't.open_pr_by_issue([{"number":5,"headRefName":"worktree-fix-prompt-only-guard"}])')"

check "the lowest PR number wins when two claim one issue" '23' \
  "$(run '' 't.open_pr_by_issue([{"number":31,"headRefName":"sana/ask-210"},{"number":23,"headRefName":"sana/ask-210"}])["ASK-210"]')"

# Partition, not filter: the in-flight set is RETURNED so the caller reports it.
# A silent drop here would read as "triage saw 116 issues and had no opinion on
# 4 of them", which is the same silent-success class this repo keeps scarring on.
check "an in-flight issue is withheld from the model" '["ASK-9"]' \
  "$(run '' '[i["identifier"] for i in t.partition_in_flight([{"identifier":"ASK-210"},{"identifier":"ASK-9"}],{"ASK-210":23})[0]]')"

check "an in-flight issue is reported, never dropped" '[["ASK-210", 23]]' \
  "$(run '' '[[i["identifier"],n] for i,n in t.partition_in_flight([{"identifier":"ASK-210"},{"identifier":"ASK-9"}],{"ASK-210":23})[1]]')"

# Must not fire when nothing is open, or a quiet board triages nothing.
check "no open PRs leaves every issue triageable" '2' \
  "$(run '' 'len(t.partition_in_flight([{"identifier":"ASK-210"},{"identifier":"ASK-9"}],{})[0])')"

echo "== apply_one: a verdict comment written by another user =="

apply_case() {  # apply_case <comment authors, comma list: me|other> <update success: 1|0>
python3 - "$TRIAGE" "$1" "$2" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("t", sys.argv[1])
t = importlib.util.module_from_spec(spec); spec.loader.exec_module(t)
t.comment_body = lambda v: "body"
authors = [a for a in sys.argv[2].split(",") if a]
issue = {"id": "i1", "comments": {"nodes": [
    {"id": f"c-{a}", "body": t.MARKER, "user": {"id": a}} for a in authors]}}
class LS:
    COMMENT_CREATE = "create"; ISSUE_UPDATE = "update"
    def __init__(self): self.calls = []
    def graphql(self, q, v):
        self.calls.append(q if q != t.COMMENT_UPDATE else "edit:" + v["id"])
        if q == t.COMMENT_UPDATE:
            return {"commentUpdate": {"success": sys.argv[3] == "1"}}
        return {}
ls = LS()
try:
    print(t.apply_one(ls, issue, {"category": "batch"}, None, "me") + " " + "|".join(ls.calls))
except RuntimeError:
    print("raised")
PY
}

# 2026-12-04: one foreign comment aborted the whole kipi-system --apply pass.
check "foreign marker only: posts this key's own verdict, never edits theirs" \
  'comment-added create' "$(apply_case other 1)"
# Review of #1013: the next pass must update that own comment, not append again.
check "foreign + own marker: edits only its own" \
  'comment-updated edit:c-me' "$(apply_case other,me 1)"
check "a refused update raises instead of reading as written" 'raised' "$(apply_case me 0)"

check "viewer id is read through the real two-argument graphql" '"u1"' \
  "$(run '' '(lambda L: t.viewer_id_of(L))(type("L",(),{"graphql":staticmethod(lambda q, v: {"viewer":{"id":"u1"}})})())')"
check "no viewer means no marker is ours (never edit a foreign one)" 'null' \
  "$(run '' 't.existing_verdict_comment({"comments":{"nodes":[{"id":"c9","body":t.MARKER,"user":{"id":"x"}}]}},None)')"

echo "== no founder bucket (founder 2026-12-04: everything is Sana's) =="

judge_case() {  # judge_case <category the model returns>
python3 - "$TRIAGE" "$1" <<'PY'
import importlib.util, json, sys, types
spec = importlib.util.spec_from_file_location("t", sys.argv[1])
t = importlib.util.module_from_spec(spec); spec.loader.exec_module(t)
t.claude_binary = lambda: "claude"; t.disk_evidence = lambda i: []; t.structural_flags = lambda i, ev: []; t.render_issue = lambda i, ev, fl: "x"
out = json.dumps({"id": "ASK-1", "category": sys.argv[2], "why": "w", "action": "a"})
t.lean_call.run = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout=out)
vs, _ = t.judge_batch([{"identifier": "ASK-1", "title": "x", "description": "", "comments": {"nodes": []}}], 5)
print(vs[0]["category"] if vs else "dropped")
PY
}

check "model's founder-decision lands as sana-decision" 'sana-decision' "$(judge_case founder-decision)"
check "no category offered to the model names the founder" 'false' \
  "$(run '' 'any("founder" in k for k in t.CATEGORIES)')"

echo
echo "passed $PASS, failed $FAIL"
[ "$FAIL" -eq 0 ]
