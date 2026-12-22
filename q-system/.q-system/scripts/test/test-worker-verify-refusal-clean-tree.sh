#!/usr/bin/env bash
# ASK-7777: a commit refused by verify must not leave the runner's edits in the
# tree, and must not log an "edits left in" row for stall-check to count.
#
# Through the real linear-worker.sh, the real Ergo build route and a real git
# pre-commit hook. The build is unfixable, so the worker's one rework pass runs
# and the commit is refused twice. Two cases:
#   clean:  the final stash succeeds, so no "edits left in" row is logged.
#   stash-fail: the final stash fails (the hook leaves index.lock on the second
#     refusal), so the dirty tree must still be visible to stall-check.
# Both cases must end with:
#   1. the two builds happened (one rework, no loop),
#   2. the attempts ledger names verify, so the reason is not lost.
set -uo pipefail
unset KIPI_ROUTE_SEAT TARGET_REPO KIPI_TARGET_REPO
export KIPI_FLEET_API_KEYS=0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
trap 'kill "${SRV_PID:-}" 2>/dev/null; [ -n "${KEEP:-}" ] && echo "kept: $WORK" || rm -rf "$WORK"' EXIT

cat > "$WORK/fixture-server.py" <<'PY'
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

def issue(ident):
    return {"id": ident, "identifier": ident, "title": "fixture " + ident,
            "description": "## Definition of Ready\nOutcome: x",
            "state": {"name": "backlog", "type": "backlog"},
            "project": {"name": "kipi-system"},
            "labels": {"nodes": [{"name": "owner:sana"}]}}

BOARD = [issue("ASK-811")]

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        data = ({"teams": {"nodes": [{"id": "t"}]}} if "teams(" in body else
                {"issues": {"nodes": BOARD,
                            "pageInfo": {"hasNextPage": False, "endCursor": None}}})
        out = json.dumps({"data": data}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out))); self.end_headers()
        self.wfile.write(out)

srv = HTTPServer(("127.0.0.1", 0), H)
print(srv.server_port, flush=True)
srv.serve_forever()
PY
python3 "$WORK/fixture-server.py" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
[ -n "${PORT:-}" ] || { echo "fixture server did not start"; exit 1; }

STUB="$WORK/stub"; mkdir -p "$STUB"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/gh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/fake-reviewer.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/fake-codex.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/notify.sh"
cat > "$STUB/claude" <<'SH'
#!/usr/bin/env bash
echo "claude $*" >> "${KIPI_TEST_CASE_DIR:?}/claude.calls"
exit 0
SH
cat > "$STUB/opencode" <<'SH'
#!/usr/bin/env bash
printf '%s\n' "$@" > "${KIPI_TEST_CASE_DIR:?}/opencode.argv"
echo call >> "${KIPI_TEST_CASE_DIR:?}/opencode.calls"
dir=""; prev=""
for a in "$@"; do [ "$prev" = "--dir" ] && dir="$a"; prev="$a"; done
[ -z "$dir" ] || echo "bad build" > "$dir/ergo-output.txt"
echo "done"
exit 0
SH
chmod +x "$STUB"/* "$WORK"/*.sh

cat > "$WORK/refusing-hook" <<'SH'
#!/usr/bin/env bash
if git diff --cached | grep -q 'bad build'; then
  echo "verify.sh FAILED (1/5): pytest:q-consult (258 selected)"
  echo "🥊 verify: verify.sh failed on the STAGED snapshot. Same script runs at pre-push and CI, so this will not pass later. (8.31 seconds)"
  if [ "${KIPI_TEST_STASH_FAIL:-0}" = "1" ]; then
    n=0
    [ ! -f "${KIPI_TEST_HOOK_COUNT:?}" ] || n="$(cat "$KIPI_TEST_HOOK_COUNT")"
    n=$((n+1)); echo "$n" > "$KIPI_TEST_HOOK_COUNT"
    if [ "$n" -ge 2 ]; then
      : > "$(git rev-parse --git-path index.lock)"
    fi
  fi
  exit 1
fi
exit 0
SH

run_case() {
  local name="$1" stash_fail="$2" base rc
  base="$WORK/$name"; mkdir -p "$base"
  git init --quiet --bare "$base/origin.git"
  git -C "$base/origin.git" symbolic-ref HEAD refs/heads/main
  git init --quiet "$base/kipi-system"
  git -C "$base/kipi-system" config user.email t@t
  git -C "$base/kipi-system" config user.name t
  printf '.linear-claims.json\n.sana-*\n.codex-*\n' > "$base/kipi-system/.gitignore"
  : > "$base/kipi-system/seed"
  git -C "$base/kipi-system" add .gitignore seed
  git -C "$base/kipi-system" commit --quiet -m seed
  git -C "$base/kipi-system" remote add origin "$base/origin.git"
  git -C "$base/kipi-system" push --quiet -u origin HEAD:main 2>/dev/null
  cp "$WORK/refusing-hook" "$base/kipi-system/.git/hooks/pre-commit"
  chmod +x "$base/kipi-system/.git/hooks/pre-commit"
  mkdir -p "$base/home"

  PATH="$STUB:$PATH" HOME="$base/home" \
     KIPI_SKEL="$base/kipi-system" KIPI_STATE_DIR="$base/state" \
     KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
     KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
     KIPI_PR_REVIEWER="bash $WORK/fake-reviewer.sh" \
     KIPI_CODEX_RUNNER="bash $WORK/fake-codex.sh" KIPI_SECOND_RUNNER_FALLBACK="" \
     KIPI_NOTIFY="$WORK/notify.sh" \
     KIPI_OPENCODE_BIN="$STUB/opencode" KIPI_BEDROCK_PROBE=true \
     KIPI_TEST_CASE_DIR="$base" KIPI_TEST_STASH_FAIL="$stash_fail" \
     KIPI_TEST_HOOK_COUNT="$base/hook-count" \
     bash "$WORKER" --apply --limit 1 > "$base/run.out" 2>&1
  rc=$?
  local wt="$base/state/worktrees/ask-811"
  local log="$base/state/linear-worker.log"

  if [ "$rc" = "0" ]; then ok "$name: worker completed its no-PR path"; else bad "$name: worker exit" "rc=$rc tail: $(tail -c 800 "$base/run.out")"; fi
  local calls
  calls="$(wc -l < "$base/opencode.calls" 2>/dev/null | tr -d ' ')"
  if [ "$calls" = "2" ]; then ok "$name: one rework pass, no loop"; else bad "$name: one rework pass" "calls=$calls"; fi

  local dirty
  dirty="$(git -C "$wt" status --porcelain 2>/dev/null | grep -v -e '^?? \.linear-claims\.json$' -e '^?? \.sana-' -e '^?? \.codex-' || true)"
  if [ "$stash_fail" = "0" ]; then
    if [ -z "$dirty" ]; then
      ok "$name: the refused run left no uncommitted runner edits"
    else
      bad "$name: clean tree after the final verify refusal" "$dirty"
    fi
    if grep -aq "edits left in" "$log" 2>/dev/null; then
      bad "$name: no edits-left-in row" "$(grep -a 'edits left in' "$log" | tail -3)"
    else
      ok "$name: no edits-left-in row"
    fi
  else
    if grep -aq "could not stash uncommitted edits" "$log" 2>/dev/null; then
      ok "$name: the final stash failure was exercised"
    else
      bad "$name: stash failure path" "$(tail -c 800 "$log")"
    fi
    if [ -n "$dirty" ]; then
      ok "$name: the failed stash left the refused edits in the tree"
    else
      bad "$name: expected dirty tree after failed stash" ""
    fi
    local row
    row="$(grep -a "edits left in" "$log" 2>/dev/null | tail -1)"
    case "$row" in
      *"WARN: ASK-811:"*"edits left in $wt"*) ok "$name: the failed stash logs an edits-left-in row for stall-check" ;;
      *) bad "$name: edits-left-in row" "row='$row'" ;;
    esac
    local counts
    counts="$(STALL="$REPO_SCRIPTS/stall-check.py" LOG="$log" python3 - <<'PY'
import datetime, importlib.util, os, pathlib
spec = importlib.util.spec_from_file_location("stall_check", os.environ["STALL"])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
out = m.read_worker_outcomes(pathlib.Path(os.environ["LOG"]),
                            datetime.datetime.now(datetime.timezone.utc))
print(out["refusals"], out["checks"].get("verify", 0))
PY
)"
    if [ "$counts" = "1 1" ]; then
      ok "$name: stall-check counts the failed stash under verify"
    else
      bad "$name: stall-check consumer count" "refusals/verify='$counts'"
    fi
  fi

  local why
  why="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('ASK-811',{}).get('why',''))" "$base/state/linear-worker-attempts.json" 2>/dev/null)"
  case "$why" in
    *"commit refused by verify"*) ok "$name: the attempts ledger names verify" ;;
    *) bad "$name: attempts reason" "why='$why'" ;;
  esac
}

run_case clean 0
run_case stash-fail 1

echo "PASS $PASS  FAIL $FAIL"
[ "$FAIL" -eq 0 ]