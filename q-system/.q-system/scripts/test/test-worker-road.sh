#!/usr/bin/env bash
# linear-worker.sh takes a ticket down the PRD OS road: `prd_road.py open` before the build,
# `verify` after the push and before the PR (ASK-3829).
#
# The REAL linear-worker.sh, prd_road.py, prd_split.py and issue_runner.py run against a fixture
# Linear server on 127.0.0.1 and a throwaway repository. gh, opencode, claude and the drafter are
# stubs. Where a case needs a given exit code, KIPI_PRD_ROAD points at a stub that gives it.
# KIPI_WORKER_UNDER_TEST points at another copy of the worker, for a broken-copy run.
set -uo pipefail
unset KIPI_ROUTE_SEAT KIPI_ROAD
export KIPI_FLEET_API_KEYS=0 KIPI_AWS_BIN=/usr/bin/false
SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$SCRIPTS/linear-worker.sh}"
REAL_ROAD="$(cd "$SCRIPTS/../../.." && pwd)/plugins/kipi-dsse/scripts/prd_road.py"
FAIL=0
check() { if eval "$2"; then echo "  ok   $1"; else FAIL=1; echo "  FAIL $1"; grep -a 'ASK-811' "$S/linear-worker.log" 2>/dev/null | tail -8 | cut -c1-400; fi; }

WORK="$(mktemp -d)"
trap 'kill "${SRV_PID:-}" 2>/dev/null; rm -rf "$WORK"' EXIT
printf '{"refuse_worktree_below_gb": 0}' > "$WORK/reaper.json"; export KIPI_WORKTREE_REAPER_CONFIG="$WORK/reaper.json"
cat > "$WORK/server.py" <<'PY'
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
work = Path(sys.argv[1])

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        one = {"id": "ASK-811", "identifier": "ASK-811", "title": "Fix the tool", "description": (work / "ticket").read_text(),
               "state": {"name": "backlog", "type": "backlog"}, "project": {"name": (work / "project").read_text()},
               "labels": {"nodes": [{"name": "owner:sana"}]}, "comments": {"nodes": []}}
        data = ({"teams": {"nodes": [{"id": "t"}]}} if "teams(" in body else {"issue": one} if "issue(" in body else
                {"issues": {"nodes": [one], "pageInfo": {"hasNextPage": False, "endCursor": None}}})
        out = json.dumps({"data": data}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

srv = HTTPServer(("127.0.0.1", 0), H)
print(srv.server_port, flush=True)
srv.serve_forever()
PY
python3 "$WORK/server.py" "$WORK" > "$WORK/port" 2>/dev/null & SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port")"; [ -n "$PORT" ] && break; sleep 0.1; done

STUB="$WORK/stub"; mkdir -p "$STUB"
printf '#!/usr/bin/env bash\nexit 0\n' | tee "$STUB/claude" > "$WORK/true.sh"
cat > "$STUB/gh" <<SH
#!/usr/bin/env bash
echo "\$*" >> "$WORK/gh.calls"
if [ -f "$WORK/closed" ]; then
  case "\$*" in
    *"/commits/"*) cat "$WORK/closed" ;;
    *"--state closed"*) printf '[{"number": 55, "state": "CLOSED", "headRefName": "sana/ask-811", "headRefOid": "%s"}]' "\$(cat "$WORK/closed")" ;;
  esac; exit 0
fi
head() { git --git-dir="\$(cat "$WORK/origin")" rev-parse refs/heads/sana/ask-811 2>/dev/null; }
case "\$*" in
  "pr create"*) touch "$WORK/pr.open" ;;
  "pr list"*"--head"*) [ ! -f "$WORK/pr.open" ] || echo 55 ;;
  "pr merge --auto"*) touch "$WORK/armed"; echo merge >> "$WORK/events" ;;
  "pr view"*"number,headRefOid"*) printf '{"number":55,"headRefOid":"%s","headRefName":"sana/ask-811","title":"built","body":"","baseRefName":"main"}' "\$(head)" ;;
  "pr view"*"headRefOid"*) head ;;
  "pr view"*"mergeStateStatus"*) echo "\${STUB_MERGE:-CLEAN}" ;;
  "pr view"*"autoMergeRequest"*) [ -f "$WORK/armed" ] && echo true || echo false ;;
  "pr view"*"baseRefName"*) echo main ;;
  "pr view"*"isDraft"*) echo false ;;
  "api -H "*"/contents/.prd-os/issues/ASK-811.md"*) git --git-dir="\$(cat "$WORK/origin")" show refs/heads/sana/ask-811:.prd-os/issues/ASK-811.md 2>/dev/null ;;
  "api repos/"*"--jq any("*) echo true ;;   # the floor's red is there
  "api repos/"*"/commits/"*"/statuses") sha="\${2%/statuses}"; sha="\${sha##*/}"
    if [ -f "$WORK/green.\$sha" ]; then printf '[{"context":"kipi/reviewer-approved","state":"success","description":"reviewed"}]'; else printf '[{"context":"kipi/reviewer-approved","state":"failure","description":"reviewer floor"}]'; fi ;;
esac
SH
printf '#!/usr/bin/env bash\necho "$*" >> "%s/drafter.calls"\n' "$WORK" > "$STUB/drafter"
cat > "$STUB/opencode" <<SH
#!/usr/bin/env bash
printf '%s\n' "\$@" > "$WORK/prompt"
while [ \$# -gt 1 ]; do [ "\$1" = "--dir" ] && dir="\$2"; shift; done
[ -f "$WORK/no-edit" ] || { echo built; cat "$WORK/edit" 2>/dev/null; } > "\$dir/tool.txt"; [ ! -f "$WORK/crash" ] || { echo "some tool error"; exit 1; }
SH
cat > "$WORK/road.py" <<PY
import json, os, sys
from pathlib import Path
verb, code = sys.argv[1], int(os.environ.get("STUB_" + sys.argv[1].upper(), "0"))
tree = Path(sys.argv[sys.argv.index("--repo-root") + 1]); order = sys.argv[sys.argv.index("--order") + 1]
state = Path(sys.argv[sys.argv.index("--state-dir") + 1]); spec = tree / ".prd-os/issues" / (order + ".md")
before = Path("$WORK/road.calls").read_text().count("seal ") if Path("$WORK/road.calls").exists() else 0
open("$WORK/road.calls", "a").write(verb + " " + order + "\n"); open("$WORK/events", "a").write("road:" + verb + "\n")
why = os.environ.get("STUB_" + verb.upper() + "_WHY", "stub")
if verb == "open":   # on every code: the real one can die after the split
    spec.parent.mkdir(exist_ok=True); spec.write_text("status: in-progress\n")
    if order != "ASK-811" and code == 2: code = 0
if verb == "seal" and code == 2 and ((os.environ.get("STUB_SEAL_NEXT") and before) or ("verify" in why and before)):
    code = 0
if verb == "seal" and code == 0:
    if not spec.exists(): spec.parent.mkdir(exist_ok=True); spec.write_bytes((state / "order.md").read_bytes())
    spec.write_text("status: closed\n")
    import subprocess
    subprocess.run(["git", "-C", str(tree), "add", "--", str(spec)], check=True)
    subprocess.run(["git", "-C", str(tree), "commit", "-qm", "seal", "--", str(spec)], check=True)
answer = {"result": {0: "passed", 3: "refused", 75: "machine", 2: "usage"}[code], "why": why}
if code == 2 and os.environ.get("STUB_SEAL_NEXT") and verb == "seal": answer["next"] = os.environ["STUB_SEAL_NEXT"]
if code == 2 and os.environ.get("STUB_OPEN_NEXT_ORDER") and verb == "open": answer["next_order"] = os.environ["STUB_OPEN_NEXT_ORDER"]
print(json.dumps(answer)); sys.exit(code)
PY
cat > "$WORK/reviewer.sh" <<SH
#!/usr/bin/env bash
pr="\$1"; while [ \$# -gt 1 ]; do [ "\$1" = --repo ] && repo="\$2"; shift; done
[ ! -f "$WORK/no-carry" ] || ! grep -q seal "$WORK/events" || exit 1
head="\$(git -C "\$repo" rev-parse HEAD)"; echo review >> "$WORK/events"; touch "$WORK/green.\$head"
mkdir -p "\$KIPI_STATE_DIR/pr-reviews"
printf '{"verdict":"APPROVE","head_sha":"%s"}' "\$head" > "\$(cd "$SCRIPTS" && . ./repo-slug-lib.sh && verdict_record_path "\$KIPI_STATE_DIR/pr-reviews" o/kipi-system "\$pr")"
SH
REAL_GIT="$(command -v git)"
cat > "$STUB/git" <<SH
#!/usr/bin/env bash
for a in "\$@"; do [ "\$a" != push ] || echo push >> "$WORK/events"; done
if [ -f "$WORK/no-push" ] && [ "\$(tail -1 "$WORK/events" 2>/dev/null)" = push ]; then exit 1; fi
exec "$REAL_GIT" "\$@"
SH

chmod +x "$STUB"/* "$WORK"/*.sh
GOOD='## Definition of Ready
- **Files:** `tool.txt`, `check.sh`
- **Check:** `bash check.sh`
- **Outcome:** it works'
BAD="${GOOD%%- *}Outcome: x"

run() {  # run <name> <slug> <ticket text> [VAR=value ...] ; sets S (state) and R (repository)
  local name="$1" slug="$2"; printf '%s' "$3" > "$WORK/ticket"; basename "$slug" | tr -d '\n' > "$WORK/project"; shift 3
  R="$WORK/$name/$(basename "$slug")"; S="$WORK/$name/state"; mkdir -p "$R/.prd-os" "$S"
  rm -f "$WORK/prompt" "$WORK/gh.calls" "$WORK/drafter.calls" "$WORK/road.calls" "$WORK/events" "$WORK/pr.open" "$WORK/armed" "$WORK/green."*
  O="$WORK/$name/$slug.git"; git init -q --bare -b main "$O"; git init -q -b main "$R"
  git -C "$R" config user.email t@t; git -C "$R" config user.name t; echo '{"config_schema_version": 1}' > "$R/.prd-os/config.json"
  printf '.linear-claims.json\n' > "$R/.gitignore"; echo old > "$R/tool.txt"; echo 'grep -q built tool.txt' > "$R/check.sh"
  git -C "$R" add -A; git -C "$R" commit -qm seed; git -C "$R" remote add origin "$O"; git -C "$R" push -q -u origin main 2>/dev/null
  printf '{"instances": [{"path": "%s", "dispatch": {"expected_remote": "https://github.com/%s.git"}}]}' "$R" "$slug" > "$WORK/registry.json"
  printf '%s' "$O" > "$WORK/origin"; touch "$WORK/approved"; work "$@"
}
work() {  # one worker run on the repository and state that `run` made
  env PATH="$STUB:$PATH" HOME="$S/home" KIPI_SKEL="$R" KIPI_SLUG_REGISTRY="$WORK/registry.json" KIPI_STATE_DIR="$S" KIPI_PRD_ROAD="$REAL_ROAD" \
    KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" KIPI_LINEAR_API_KEY=fixture KIPI_PR_REVIEWER="$WORK/true.sh" \
    KIPI_CODEX_RUNNER="$WORK/true.sh" KIPI_SECOND_RUNNER_FALLBACK="" KIPI_NOTIFY="$WORK/true.sh" KIPI_DOR_DRAFTER="$STUB/drafter" \
    KIPI_OPENCODE_BIN="$STUB/opencode" KIPI_BEDROCK_PROBE=true "$@" bash "$WORKER" --apply --limit 1 > "$S/out" 2>&1
}
B=refs/heads/sana/ask-811
log() { grep -aq -- "$1" "$S/linear-worker.log"; }
attempts() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("ASK-811",{}).get("count",0))' "$S/linear-worker-attempts.json" 2>/dev/null || echo 0; }
pr_asked() { grep -q '^pr create' "$WORK/gh.calls"; }
merge_asked() { grep -q '^pr merge --auto --squash 55' "$WORK/gh.calls"; }
STUBBED="KIPI_PRD_ROAD=$WORK/road.py"
run report o/kipi-system "$GOOD"
check "report: the order is kept for the seal, not in the branch, where the merge gate would hold the PR" \
  'grep -q "^status: in-progress" "$S/road/o-kipi-system/ASK-811/order.md" && ! git -C "$O" cat-file -e "$B:.prd-os/issues/ASK-811.md" 2>/dev/null && [ -z "$(git -C "$S/worktrees/ask-811" status --porcelain)" ]'
check "report: the build is in the branch, verify passed, the worker opens the PR" 'git -C "$O" show "$B:tool.txt" | grep -q built && log "road verify passed" && pr_asked'
check "the builder is not told to open a PR" '[ -s "$WORK/prompt" ] && ! grep -v -e "Do NOT open a PR" -e "^RUNNER NOTE" "$WORK/prompt" | grep -Eiq "open (a|the) PR"'

check "the time limit names the first green commit and leaves the PR to step 6" 'grep -q "^first green commit (step 6 says who opens the PR), and do not start" "$WORK/prompt"'

run report-bad o/kipi-system "$BAD"
check "report: a refused open is logged and the build goes on" 'log "road open refused" && [ -s "$WORK/prompt" ] && pr_asked && [ ! -f "$WORK/drafter.calls" ]'

run on o/kipi-system "$GOOD" KIPI_ROAD=on
check "on: the order is in the pushed branch beside the build, verify passed, the worker opens the PR" \
  'git -C "$O" show "$B:.prd-os/issues/ASK-811.md" | grep -q "^status: in-progress" && log "road verify passed" && pr_asked && ! grep -q "title The order of" "$WORK/gh.calls"'

touch "$WORK/no-edit"
git -C "$O" update-ref "$B" "$B~1"; git -C "$S/worktrees/ask-811" reset -q --keep "$(git -C "$O" rev-parse "$B")"
git -C "$O" rev-parse "$B" | tr -d '\n' > "$WORK/closed"; rm -f "$WORK/gh.calls"; work KIPI_ROAD=on; rm "$WORK/closed"
check "on: a round that built nothing at a closed PR's head opens no second PR" 'log "closed PR #55 already had head" && ! pr_asked && ! git -C "$O" cat-file -e "$B:.prd-os/issues/ASK-811.md" 2>/dev/null'
run late o/kipi-system "$GOOD" "$STUBBED" STUB_OPEN=75
check "an open that dies after the split leaves no order to a run that changed nothing" 'log "road open machine" && [ "$(git -C "$R" rev-parse "$B")" = "$(git -C "$R" rev-parse main)" ] && ! pr_asked'
run idle o/kipi-system "$GOOD" KIPI_ROAD=on; rm "$WORK/no-edit"
check "a run that changed nothing leaves no order and no PR" 'log "road open passed" && [ "$(git -C "$R" rev-parse "$B")" = "$(git -C "$R" rev-parse main)" ] && ! pr_asked'

run on-bad o/kipi-system "$BAD" KIPI_ROAD=on
check "on: a refused open builds nothing and costs no attempt" 'log "road open refused" && [ ! -f "$WORK/prompt" ] && [ "$(attempts)" = 0 ]'
check "on: a refused open starts the drafter for the ticket" 'grep -q -- "--issue ASK-811" "$WORK/drafter.calls"'

for code in 75 2; do
  run "on-open-$code" o/kipi-system "$GOOD" KIPI_ROAD=on "$STUBBED" STUB_OPEN=$code
  check "on: open exit $code holds the ticket: no build, no attempt, no drafter" '[ -s "$WORK/road.calls" ] && [ ! -f "$WORK/prompt" ] && [ "$(attempts)" = 0 ] && [ ! -f "$WORK/drafter.calls" ]'
  run "on-verify-$code" o/kipi-system "$GOOD" KIPI_ROAD=on "$STUBBED" STUB_VERIFY=$code
  check "on: verify exit $code opens no PR and costs no attempt" 'grep -q verify "$WORK/road.calls" && ! pr_asked && [ "$(attempts)" = 0 ]'
done
run on-verify-3 o/kipi-system "$GOOD" KIPI_ROAD=on "$STUBBED" STUB_VERIFY=3
check "on: a refused verify opens no PR and is one attempt" 'grep -q verify "$WORK/road.calls" && ! pr_asked && [ "$(attempts)" = 1 ] && [ ! -f "$WORK/drafter.calls" ] && grep -q "pr=order-refused" "$S"/*'
mkdir -p "$WORK/on-verify-cap/state"; echo '{"ASK-811": {"count": 2}}' > "$WORK/on-verify-cap/state/linear-worker-attempts.json"
run on-verify-cap o/kipi-system "$GOOD" KIPI_ROAD=on "$STUBBED" STUB_VERIFY=3
check "on: the third refused verify starts the drafter for the ticket" '[ "$(attempts)" = 0 ] && grep -q -- "--issue ASK-811" "$WORK/drafter.calls"'
rm -f "$WORK/prompt" "$WORK/drafter.calls"; work KIPI_ROAD=on "$STUBBED" STUB_VERIFY=3
check "on: the rewritten ticket is built again and charged from one" '[ -s "$WORK/prompt" ] && [ "$(attempts)" = 1 ] && [ ! -f "$WORK/drafter.calls" ]'
python3 "$(dirname "$WORKER")/attempts-ledger.py" "$S/linear-worker-attempts.json" bump-attempt ASK-811 "x" >/dev/null; work KIPI_ROAD=on "$STUBBED" STUB_VERIFY=3
check "on: a second cap keeps its three attempts and drafts no second time" '[ "$(attempts)" = 3 ] && [ ! -f "$WORK/drafter.calls" ]'

mkdir -p "$WORK/on-redraft/state"; echo '{"ASK-811": {"count": 2}}' > "$WORK/on-redraft/state/linear-worker-attempts.json"
run on-redraft o/kipi-system "${GOOD//bash check.sh/test -f tool.txt}" KIPI_ROAD=on
printf '%s' "$GOOD" > "$WORK/ticket"; work KIPI_ROAD=on
check "on: the rewritten ticket gets an order of its own, and its build a PR" '[ -f "$WORK/drafter.calls" ] && git -C "$O" show "$B:.prd-os/issues/ASK-811.md" | grep -q -- "- bash check.sh" && pr_asked'

# The two places of the prompt that the road changes, as they were before it (PR 1813).
cat > "$WORK/old-prompt" <<'OLD'
So: commit each finished step as you go, keep every commit one you would ship, open the PR (or push to
the existing one) right after the first green commit, and do not start a command or a background task
that will outlast the time left. Time spent waiting on background work after your turn ends still counts.
6. Open a PR. DO NOT MERGE. DO NOT close the issue - closeout runs through /issue-verify and /issue-closeout.
   OPEN IT BEFORE YOUR TURN ENDS. Never finish on "I'll open the PR once X finishes" -- your turn
   ends there and the PR never exists, so the review never runs and the work is stranded (observed
   on ASK-184). If a check is still running, open the PR FIRST and post the result as a comment.
OLD
road_places() { sed -n -e '/^So: commit each finished step/,/^that will outlast/p' -e '/^6\. /,/^7\. /{/^7\. /!p;}' "$WORK/prompt"; }
for case in "o/chief on" "o/other on" "o/kipi-system off"; do
  run "off-${case// /-}" "${case% *}" "$GOOD" KIPI_ROAD="${case#* }" "$STUBBED"
  check "KIPI_ROAD=${case#* } on ${case% *}: built, no road call, the prompt from before the road" '[ ! -f "$WORK/road.calls" ] && pr_asked && road_places | cmp -s - "$WORK/old-prompt"'
done
run seal-ok o/kipi-system "$GOOD" KIPI_ROAD=on "$STUBBED" KIPI_PR_REVIEWER="$WORK/reviewer.sh"
check "approved: seal, push, carry, then arm" '[ "$(uniq "$WORK/events" | tail -4 | tr "\n" " ")" = "road:seal push review merge " ] && merge_asked && git -C "$O" show "$B:.prd-os/issues/ASK-811.md" | grep -q "^status: closed"'
touch "$WORK/no-carry"; run seal-died o/kipi-system "$GOOD" KIPI_ROAD=on "$STUBBED" KIPI_PR_REVIEWER="$WORK/reviewer.sh"
merge_asked && held=no || held=yes; rm -- "$WORK/no-carry" "$WORK/prompt"; work KIPI_ROAD=on "$STUBBED" KIPI_PR_REVIEWER="$WORK/reviewer.sh"
check "a sealed head without its approval: held, and the next run carries and arms with no build" '[ "$held" = yes ] && merge_asked && [ ! -f "$WORK/prompt" ] && [ "$(grep -c "^seal" "$WORK/road.calls")" = 1 ]'
for code in 3 75 2; do
  run "seal-$code" o/kipi-system "$GOOD" KIPI_ROAD=on "$STUBBED" STUB_SEAL=$code KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0
  want=0; [ "$code" != 3 ] || want=1
  check "seal $code: not armed, refusal accounting" '! merge_asked && [ "$(attempts)" = "$want" ] && log "not sealed ("'
done
run seal-behind o/kipi-system "$GOOD" KIPI_ROAD=on "$STUBBED" STUB_SEAL=75 KIPI_PR_REVIEWER="$WORK/reviewer.sh"
C="$WORK/seal-behind/other"; git clone -q -b sana/ask-811 "$O" "$C"; git -C "$C" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "moved"; git -C "$C" push -q
sha="$(git -C "$C" rev-parse HEAD)"; sed "s/\"head_sha\":\"[0-9a-f]*\"/\"head_sha\":\"$sha\"/" "$S"/pr-reviews/*.verdict.json > "$WORK/v"; cat "$WORK/v" > "$(ls "$S"/pr-reviews/*.verdict.json)"
work KIPI_ROAD=on "$STUBBED" STUB_SEAL=75 KIPI_PR_REVIEWER="$WORK/reviewer.sh"
check "the tree follows an approved PR that moved, and the seal is asked again" '[ "$(git -C "$S/worktrees/ask-811" rev-parse HEAD)" = "$sha" ] && [ "$(grep -c "^seal" "$WORK/road.calls")" = 2 ]'
work KIPI_ROAD=on "$STUBBED" STUB_SEAL=75 KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_NOTIFY="$STUB/drafter"
check "the third hold in a row is said out loud" 'grep -q "did not close in 3 runs" "$WORK/drafter.calls"'
carried() { sed 's/"head_sha":"[0-9a-f]*"/"head_sha":"0000000"/' "$WORK/v" > "$(ls "$S"/pr-reviews/*.verdict.json)"; rm -f -- "$WORK/prompt"; }; touch "$WORK/green.$sha"; carried
work KIPI_ROAD=on "$STUBBED" STUB_SEAL=75 STUB_MERGE=DIRTY KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0
check "a carried approval that conflicts gets its round, not an arm" '! merge_asked && [ -f "$WORK/prompt" ]'; carried
work KIPI_ROAD=on "$STUBBED" KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0
check "a carried approval is sealed and armed with no build" 'merge_asked && [ ! -f "$WORK/prompt" ]'
run seal-refused o/kipi-system "$GOOD" KIPI_ROAD=on "$STUBBED" STUB_SEAL=3 STUB_SEAL_WHY="no answer to finding-7" KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0
touch "$WORK/crash"; work KIPI_ROAD=on "$STUBBED" STUB_SEAL=3 KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0; crashed="$(attempts)"; rm "$WORK/crash" "$WORK/prompt"; work KIPI_ROAD=on "$STUBBED" STUB_SEAL=3 KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0
check "a refused seal goes back to the builder with the reason, and a crashed build is charged once" 'grep -q "refused to close its order: no answer to finding-7" "$WORK/prompt" && ! merge_asked && [ "$crashed" = 2 ]'
for i in 1 2 3 4; do work KIPI_ROAD=on "$STUBBED" STUB_SEAL=3 KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0; done; rm -f -- "$WORK/prompt"
work KIPI_ROAD=on "$STUBBED" STUB_SEAL=3 KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0
check "builds that leave the refused head as it was reach the attempt cap" '[ ! -f "$WORK/prompt" ] && [ "$(attempts)" = 3 ]'
run seal-next o/kipi-system "$GOOD" KIPI_ROAD=on "$STUBBED" STUB_SEAL=2 STUB_SEAL_NEXT="KIPI_REVIEW_LIGHT=0 bash pr-review-agent.sh 55" KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0
check "seal asks for a full read: one review, seal again, then arm" '[ "$(uniq "$WORK/events" | tail -6 | tr "\n" " ")" = "road:seal review road:seal push review merge " ] && merge_asked'
run seal-order o/kipi-system "$GOOD" KIPI_ROAD=on "$STUBBED" STUB_OPEN=2 STUB_OPEN_NEXT_ORDER=ASK-811-r2 KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0
check "a closed order gives way to the next one, and that one is sealed" 'grep -q "^seal ASK-811-r2" "$WORK/road.calls" && merge_asked'
run seal-verify o/kipi-system "$GOOD" KIPI_ROAD=on "$STUBBED" STUB_SEAL=2 STUB_SEAL_WHY="$(printf 'a/long/path%.0s ' {1..40}) run verify first" KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0
check "seal usage asking for verify: verify, seal again, then arm" '[ "$(grep -E "^(seal|verify)" "$WORK/road.calls" | tail -3 | cut -d" " -f1 | tr "\n" " ")" = "seal verify seal " ] && merge_asked'
run seal-report o/kipi-system "$GOOD" KIPI_ROAD=report "$STUBBED" STUB_SEAL=3 KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0
check "report: a refused seal still arms and costs no attempt" 'merge_asked && [ "$(attempts)" = 0 ]'
run seal-off o/kipi-system "$GOOD" KIPI_ROAD=off "$STUBBED" STUB_SEAL=0 KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0
check "off: the old arm runs without a seal" 'merge_asked && ! grep -q "^seal" "$WORK/road.calls" 2>/dev/null'
# The second and third run after a held or refused seal: PR 1839's three review rounds each found a hole there.
drop() { [ ! -f "$1" ] || rm -- "$1"; }
built() { [ -f "$WORK/prompt" ]; }
said() { grep -c "did not close in 3 runs" "$WORK/drafter.calls" 2>/dev/null; }
SEAL=(KIPI_ROAD=on "$STUBBED" KIPI_PR_REVIEWER="$WORK/reviewer.sh" KIPI_ROAD_FLOOR_SECONDS=0 KIPI_NOTIFY="$STUB/drafter")
again() { drop "$WORK/prompt"; work "${SEAL[@]}" "$@"; }
run runs-machine o/kipi-system "$GOOD" "${SEAL[@]}" STUB_SEAL=75
again STUB_SEAL=75; b=$(built && echo b); again STUB_SEAL=2; again STUB_SEAL=75; n=$(said); again
check "four held runs, then a seal: said once, no build, no attempt, armed" '[ -z "$b" ] && [ "$n" = 1 ] && [ "$(attempts)" = 0 ] && ! built && merge_asked'
run runs-push o/kipi-system "$GOOD" "${SEAL[@]}" STUB_SEAL=75
touch "$WORK/no-push"; again; a=$(merge_asked && echo a); again; a="$a$(merge_asked && echo a)$(built && echo b)"; drop "$WORK/no-push"; again
check "the push of the seal fails in two runs: one seal, no build, no attempt, then armed" '[ -z "$a" ] && merge_asked && ! built && [ "$(attempts)" = 0 ] && [ "$(grep -c "^seal" "$WORK/road.calls")" = 2 ]'
touch "$WORK/no-carry"; run runs-carry o/kipi-system "$GOOD" "${SEAL[@]}"; again; again; b=$(built && echo b); drop "$WORK/no-carry"; again
check "the approval does not carry in three runs, then does: no build, no attempt, armed" '[ -z "$b" ] && ! built && [ "$(attempts)" = 0 ] && merge_asked'
run runs-repair o/kipi-system "$GOOD" "${SEAL[@]}" STUB_SEAL=3; one=$(attempts)
echo two > "$WORK/edit"; again STUB_SEAL=75; two=$(attempts); again; drop "$WORK/edit"
check "refused, a repair whose seal meets a machine fault, then a seal: one attempt, armed" '[ "$one$two$(attempts)" = 111 ] && merge_asked && ! built'
run runs-crash o/kipi-system "$GOOD" "${SEAL[@]}" STUB_SEAL=3; one=$(attempts)
again STUB_SEAL=3 KIPI_PR_REVIEWER="$WORK/true.sh"; two=$(attempts); touch "$WORK/crash"; again STUB_SEAL=3; three=$(attempts); drop "$WORK/crash"
check "refused, a build that changed nothing, a crash: one attempt per run" '[ "$one$two$three" = 123 ]'
exit $FAIL
