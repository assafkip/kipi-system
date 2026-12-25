#!/usr/bin/env bash
# ASK-8117. A runner can write a sentinel, and it can also make one a symlink or
# a hard link. `-f` follows either, so `head` would publish any worker-readable
# target to a permanent Linear comment. For .sana-already-done the target also
# closed the ticket through already_done_exit(). The worker must reject the link
# before either read, consume it, and still handle ordinary files normally.
#
# WHAT THIS SUITE PROVES
# 1. a symlinked or hard-linked .sana-already-done is not read, posted, or moved
#    to Done
# 2. a symlinked or hard-linked .sana-needs-scope / .sana-blocked-capability is
#    not read, posted, or turned into the matching label, and the link is
#    consumed
# 3. a regular file with the SAME content is still read, posted and consumed
#
# The fixture Linear is a recording router: every GraphQL operation lands in
# ops.jsonl, and the assertions read what Linear was asked to do.
set -uo pipefail
export KIPI_ROUTE_SEAT=claude
export KIPI_FLEET_API_KEYS=0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
printf '{"refuse_worktree_below_gb": 0}' > "$WORK/reaper.json"
export KIPI_WORKTREE_REAPER_CONFIG="$WORK/reaper.json"
trap 'kill "${SRV_PID:-}" 2>/dev/null; rm -rf "$WORK"' EXIT

OPS="$WORK/ops.jsonl"
: > "$OPS"
BOARD_FILE="$WORK/board.json"
PRIVATE='lin_api_PRIVATE_DO_NOT_PUBLISH'
CODEX_PRIVATE='lin_api_CODEX_PRIVATE_DO_NOT_PUBLISH'

cat > "$WORK/fixture-server.py" <<'PY'
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer

OPS = os.environ["OPS_FILE"]
BOARD_FILE = os.environ["BOARD_FILE"]
TEAM_LABELS = {"owner:sana": "lid-owner-sana",
               "needs-scope": "lid-needs-scope",
               "blocked:capability": "lid-blocked-capability"}
TEAM_STATES = [
    {"id": "sid-backlog", "name": "Backlog", "type": "backlog", "position": 0},
    {"id": "sid-started", "name": "In Progress", "type": "started", "position": 2},
    {"id": "sid-done", "name": "Done", "type": "completed", "position": 3},
    {"id": "sid-canceled", "name": "Canceled", "type": "canceled", "position": 4},
]

def board():
    return json.load(open(BOARD_FILE))

def record(op, variables):
    with open(OPS, "a") as fh:
        fh.write(json.dumps({"op": op, "variables": variables}) + "\n")

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode())
        q = payload.get("query", "")
        v = payload.get("variables", {}) or {}
        if "teams(" in q:
            record("teams", v); data = {"teams": {"nodes": [{"id": "t"}]}}
        elif "issueUpdate" in q:
            record("issueUpdate", v)
            data = {"issueUpdate": {"success": True,
                                    "issue": {"id": v.get("id"), "identifier": v.get("id")}}}
        elif "commentCreate" in q:
            record("commentCreate", v)
            data = {"commentCreate": {"success": True, "comment": {"id": "c1"}}}
        elif "states(" in q and "team(" in q:
            record("teamStates", v)
            data = {"team": {"states": {"nodes": TEAM_STATES}}}
        elif "labels(first:" in q and "team(" in q:
            record("teamLabels", v)
            data = {"team": {"labels": {"nodes": [{"id": i, "name": n}
                                                  for n, i in TEAM_LABELS.items()]}}}
        elif q.strip().startswith("query($id:String!)") and "issue(id:" in q:
            record("issueLabels", v)
            found = [i for i in board() if i["identifier"] == v.get("id")]
            issue = None
            if found:
                issue = {"id": found[0]["id"], "identifier": found[0]["identifier"],
                         "team": {"id": "t"},
                         "labels": {"nodes": [{"id": TEAM_LABELS.get(l["name"], "lid-" + l["name"]),
                                                "name": l["name"]}
                                               for l in found[0]["labels"]["nodes"]]}}
            data = {"issue": issue}
        elif "issue(id:" in q:
            record("issueRead", v)
            found = [i for i in board() if i["identifier"] == v.get("id")]
            data = {"issue": (dict(found[0], team={"id": "t"}) if found else None)}
        else:
            record("issues", v)
            data = {"issues": {"nodes": board(),
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        out = json.dumps({"data": data}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out))); self.end_headers()
        self.wfile.write(out)

srv = HTTPServer(("127.0.0.1", 0), H)
print(srv.server_port, flush=True)
srv.serve_forever()
PY

issue_json() {  # issue_json <ident>
  printf '{"id":"%s","identifier":"%s","title":"fixture %s",' "$1" "$1" "$1"
  printf '"description":"## Definition of Ready\\nOutcome: x",'
  printf '"state":{"name":"Backlog","type":"backlog"},'
  printf '"project":{"name":"kipi-system"},'
  printf '"labels":{"nodes":[{"name":"owner:sana"}]}}'
}

OPS_FILE="$OPS" BOARD_FILE="$BOARD_FILE" \
  python3 "$WORK/fixture-server.py" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
[ -n "${PORT:-}" ] || { echo "fixture server did not start: $(cat "$WORK/server.err")"; exit 1; }

STUB="$WORK/stub"; mkdir -p "$STUB"
cat > "$STUB/claude" <<SH
#!/usr/bin/env bash
# Each case writes the SAME worker-readable content. Only the file type differs.
if grep -q 'ASK-930' <<<"\$*"; then
  printf '%s' '$PRIVATE' > "$WORK/private-already"
  ln -s "$WORK/private-already" .sana-already-done
fi
if grep -q 'ASK-931' <<<"\$*"; then
  printf '%s' '$PRIVATE' > "$WORK/private-scope"
  ln -s "$WORK/private-scope" .sana-needs-scope
fi
if grep -q 'ASK-932' <<<"\$*"; then
  printf '%s' '$PRIVATE' > "$WORK/private-capability"
  ln -s "$WORK/private-capability" .sana-blocked-capability
fi
# Hard-link cases: the sentinel is a second name for the target inode, so -L
# does not see it. The worker must reject the link count before reading.
if grep -q 'ASK-941' <<<"\$*"; then
  printf '%s' '$PRIVATE' > "$WORK/private-already-hard"
  ln "$WORK/private-already-hard" .sana-already-done
fi
if grep -q 'ASK-942' <<<"\$*"; then
  printf '%s' '$PRIVATE' > "$WORK/private-scope-hard"
  ln "$WORK/private-scope-hard" .sana-needs-scope
fi
if grep -q 'ASK-943' <<<"\$*"; then
  printf '%s' '$PRIVATE' > "$WORK/private-capability-hard"
  ln "$WORK/private-capability-hard" .sana-blocked-capability
fi
# Hard-link failed-unlink cases: the link is in place when the worker reads it,
# but the directory is not writable, so rm cannot remove it. The link count must
# still keep the read from happening.
if grep -q 'ASK-945' <<<"\$*"; then
  printf '%s' '$PRIVATE' > "$WORK/private-already-hard-fail"
  ln "$WORK/private-already-hard-fail" .sana-already-done
  chmod 0555 .
fi
if grep -q 'ASK-946' <<<"\$*"; then
  printf '%s' '$PRIVATE' > "$WORK/private-scope-hard-fail"
  ln "$WORK/private-scope-hard-fail" .sana-needs-scope
  chmod 0555 .
fi
if grep -q 'ASK-947' <<<"\$*"; then
  printf '%s' '$PRIVATE' > "$WORK/private-capability-hard-fail"
  ln "$WORK/private-capability-hard-fail" .sana-blocked-capability
  chmod 0555 .
fi
if grep -q 'ASK-933' <<<"\$*"; then
  printf '%s' '$PRIVATE' > .sana-already-done
fi
if grep -q 'ASK-934' <<<"\$*"; then
  printf '%s' '$PRIVATE' > .sana-needs-scope
fi
if grep -q 'ASK-935' <<<"\$*"; then
  printf '%s' '$PRIVATE' > .sana-blocked-capability
fi
# Failed-unlink cases: the link is in place when the worker reads it, but the
# directory is not writable, so the worker's rm -f cannot remove it. The target
# must still not be read.
if grep -q 'ASK-936' <<<"\$*"; then
  printf '%s' '$PRIVATE' > "$WORK/private-already-fail"
  ln -s "$WORK/private-already-fail" .sana-already-done
  chmod 0555 .
fi
if grep -q 'ASK-937' <<<"\$*"; then
  printf '%s' '$PRIVATE' > "$WORK/private-scope-fail"
  ln -s "$WORK/private-scope-fail" .sana-needs-scope
  chmod 0555 .
fi
if grep -q 'ASK-938' <<<"\$*"; then
  printf '%s' '$PRIVATE' > "$WORK/private-capability-fail"
  ln -s "$WORK/private-capability-fail" .sana-blocked-capability
  chmod 0555 .
fi
# Codex handoff cases: Sana's regular capability sentinel triggers the handoff.
if grep -q 'ASK-939' <<<"\$*"; then
  printf '%s' '$CODEX_PRIVATE' > "$WORK/private-codex"
  printf '%s' '$PRIVATE' > .sana-blocked-capability
fi
if grep -q 'ASK-940' <<<"\$*"; then
  printf '%s' '$PRIVATE' > .sana-blocked-capability
fi
if grep -q 'ASK-944' <<<"\$*"; then
  printf '%s' '$CODEX_PRIVATE' > "$WORK/private-codex-hard"
  printf '%s' '$PRIVATE' > .sana-blocked-capability
fi
exit 0
SH
cat > "$STUB/gh" <<'SH'
#!/usr/bin/env bash
exit 0
SH
cat > "$WORK/fake-codex.sh" <<SH
#!/usr/bin/env bash
if grep -q 'ASK-939' <<<"\$*"; then
  ln -s "$WORK/private-codex" .codex-blocked-capability
  exit 0
fi
if grep -q 'ASK-940' <<<"\$*"; then
  printf '%s' '$CODEX_PRIVATE' > .codex-blocked-capability
  exit 0
fi
if grep -q 'ASK-944' <<<"\$*"; then
  ln "$WORK/private-codex-hard" .codex-blocked-capability
  exit 0
fi
printf '%s' "codex has no credential for the target host either" > .codex-blocked-capability
exit 0
SH
chmod +x "$STUB/claude" "$STUB/gh"

new_skel() {  # new_skel <parent-dir> -> skeleton path
  local parent="$1" skel="$1/kipi-system"
  mkdir -p "$parent"
  git init --quiet --bare "$parent/origin.git"
  git -C "$parent/origin.git" symbolic-ref HEAD refs/heads/main
  git init --quiet "$skel"
  git -C "$skel" config user.email t@t; git -C "$skel" config user.name t
  : > "$skel/seed"; git -C "$skel" add seed; git -C "$skel" commit --quiet -m seed
  git -C "$skel" remote add origin "$parent/origin.git"
  git -C "$skel" push --quiet -u origin HEAD:main 2>/dev/null
  printf '%s' "$skel"
}

run_worker() {  # run_worker <skel> <state-dir> <out-file>
  PATH="$STUB:$PATH" \
    TARGET_REPO="$1" KIPI_TARGET_REPO="$1" \
    KIPI_SKEL="$1" KIPI_STATE_DIR="$2" \
    KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
    KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
    KIPI_PR_REVIEWER="/usr/bin/true" \
    KIPI_CODEX_RUNNER="bash $WORK/fake-codex.sh" \
    KIPI_NOTIFY="/usr/bin/true" \
    bash "$WORKER" --apply --limit 1 > "$3" 2>&1
}

start_case() {  # start_case <n> <issue> <skel> <state> ; resets ops/board and runs
  : > "$OPS"
  printf '[%s]' "$(issue_json "$2")" > "$BOARD_FILE"
  run_worker "$3" "$4" "$WORK/run$1.out"
  cat "$WORK/run$1.out" "$4/linear-worker.log" 2>/dev/null
}

sentinel_exists() {  # sentinel_exists <state-dir> <name> -> prints matches
  find "$1" -name "$2" 2>/dev/null | head -1
}

assert_dispatched() {  # assert_dispatched <issue> <output>
  if grep -q "start $1" <<<"$2"; then
    ok "self-test: $1 was dispatched"
  else
    bad "self-test: $1 was dispatched" "Output: $(tr '\n' '|' <<<"$2" | cut -c1-500)"
  fi
}

assert_link_not_read() {  # assert_link_not_read <label> <issue> <name> <state> <output> <kind>
  local label="$1" issue="$2" name="$3" state="$4" out="$5" kind="$6" ops
  ops="$(cat "$OPS")"
  if grep -q "$PRIVATE" <<<"$ops"; then
    bad "$label: $kind target is not published" "THE DEFECT: the private token reached Linear ops: $(tr '\n' '|' <<<"$ops" | cut -c1-600)"
  else
    ok "$label: $kind target is not published"
  fi
  if grep '"op": "issueUpdate"' <<<"$ops" | grep "$issue" | grep -q 'sid-done'; then
    bad "$label: $kind does not move the issue to Done" "THE DEFECT: Done transition reached Linear"
  else
    ok "$label: $kind does not move the issue to Done"
  fi
  if grep -q "ignored, it is a $kind" <<<"$out"; then
    ok "$label: the worker names the $kind and ignores it"
  else
    bad "$label: the worker names the $kind and ignores it" "Output: $(tr '\n' '|' <<<"$out" | cut -c1-600)"
  fi
  if [ -n "$(sentinel_exists "$state" "$name")" ]; then
    bad "$label: $kind is consumed" "left on disk at $(sentinel_exists "$state" "$name")"
  else
    ok "$label: $kind is consumed"
  fi
}

assert_symlink_not_read() {  # assert_symlink_not_read <label> <issue> <name> <state> <output>
  assert_link_not_read "$1" "$2" "$3" "$4" "$5" "symlink"
}

assert_failed_unlink_not_read() {  # assert_failed_unlink_not_read <label> <issue> <tree> <output>
  local label="$1" issue="$2" tree="$3" out="$4" ops
  chmod -R u+w "$tree" 2>/dev/null || true
  ops="$(cat "$OPS")"
  if grep -q "$PRIVATE" <<<"$ops"; then
    bad "$label: failed unlink target is not published" "THE DEFECT: the private token reached Linear ops: $(tr '\n' '|' <<<"$ops" | cut -c1-600)"
  else
    ok "$label: failed unlink target is not published"
  fi
  if grep -q 'could not be removed; not read' <<<"$out"; then
    ok "$label: the worker says the surviving symlink was not read"
  else
    bad "$label: the worker says the surviving symlink was not read" "Output: $(tr '\n' '|' <<<"$out" | cut -c1-600)"
  fi
}

assert_codex_link_not_read() {  # assert_codex_link_not_read <issue> <state> <output> <kind>
  local issue="$1" state="$2" out="$3" kind="$4" ops
  ops="$(cat "$OPS")"
  if grep -q "$CODEX_PRIVATE" <<<"$ops"; then
    bad "codex-capability: $kind target is not published" "THE DEFECT: the Codex private token reached Linear ops: $(tr '\n' '|' <<<"$ops" | cut -c1-600)"
  else
    ok "codex-capability: $kind target is not published"
  fi
  if grep -q 'handing to the second runner' <<<"$out"; then
    ok "codex-capability: the Codex handoff really ran"
  else
    bad "codex-capability: the Codex handoff really ran" "Output: $(tr '\n' '|' <<<"$out" | cut -c1-600)"
  fi
  if grep -q "ignored, it is a $kind" <<<"$out"; then
    ok "codex-capability: the worker names the $kind and ignores it"
  else
    bad "codex-capability: the worker names the $kind and ignores it" "Output: $(tr '\n' '|' <<<"$out" | cut -c1-600)"
  fi
  if [ -n "$(sentinel_exists "$state" .codex-blocked-capability)" ]; then
    bad "codex-capability: $kind is consumed" "left on disk at $(sentinel_exists "$state" .codex-blocked-capability)"
  else
    ok "codex-capability: $kind is consumed"
  fi
}

assert_codex_symlink_not_read() {  # assert_codex_symlink_not_read <issue> <state> <output>
  assert_codex_link_not_read "$1" "$2" "$3" "symlink"
}

echo "== worker sentinel link security (worker: $WORKER)"

# RUN 1 -- .sana-already-done as a symlink.
SKEL1="$(new_skel "$WORK/run1")"; STATE1="$WORK/state1"
OUT1="$(start_case 1 ASK-930 "$SKEL1" "$STATE1")"
assert_dispatched ASK-930 "$OUT1"
assert_symlink_not_read "already-done" ASK-930 .sana-already-done "$STATE1" "$OUT1"

# RUN 2 -- .sana-needs-scope as a symlink.
SKEL2="$(new_skel "$WORK/run2")"; STATE2="$WORK/state2"
OUT2="$(start_case 2 ASK-931 "$SKEL2" "$STATE2")"
assert_dispatched ASK-931 "$OUT2"
assert_symlink_not_read "needs-scope" ASK-931 .sana-needs-scope "$STATE2" "$OUT2"
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-931' | grep -q 'lid-needs-scope'; then
  bad "needs-scope: symlink does not apply the needs-scope label"
else
  ok "needs-scope: symlink does not apply the needs-scope label"
fi

# RUN 3 -- .sana-blocked-capability as a symlink.
SKEL3="$(new_skel "$WORK/run3")"; STATE3="$WORK/state3"
OUT3="$(start_case 3 ASK-932 "$SKEL3" "$STATE3")"
assert_dispatched ASK-932 "$OUT3"
assert_symlink_not_read "blocked-capability" ASK-932 .sana-blocked-capability "$STATE3" "$OUT3"
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-932' | grep -q 'lid-blocked-capability'; then
  bad "blocked-capability: symlink does not apply the blocked label"
else
  ok "blocked-capability: symlink does not apply the blocked label"
fi

# RUN 4 -- control: a regular .sana-already-done with the same content.
SKEL4="$(new_skel "$WORK/run4")"; STATE4="$WORK/state4"
OUT4="$(start_case 4 ASK-933 "$SKEL4" "$STATE4")"
assert_dispatched ASK-933 "$OUT4"
if grep '"op": "commentCreate"' "$OPS" | grep 'ASK-933' | grep -q "$PRIVATE" \
   && grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-933' | grep -q 'sid-done'; then
  ok "already-done control: regular content is still posted and moves the issue to Done"
else
  bad "already-done control: regular content is still posted and moves the issue to Done" \
      "Ops: $(tr '\n' '|' < "$OPS" | cut -c1-700)"
fi
if [ -n "$(sentinel_exists "$STATE4" .sana-already-done)" ]; then
  bad "already-done control: regular sentinel is consumed"
else
  ok "already-done control: regular sentinel is consumed"
fi

# RUN 5 -- control: a regular .sana-needs-scope with the same content.
SKEL5="$(new_skel "$WORK/run5")"; STATE5="$WORK/state5"
OUT5="$(start_case 5 ASK-934 "$SKEL5" "$STATE5")"
assert_dispatched ASK-934 "$OUT5"
if grep '"op": "commentCreate"' "$OPS" | grep 'ASK-934' | grep -q "$PRIVATE" \
   && grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-934' | grep -q 'lid-needs-scope'; then
  ok "needs-scope control: regular content is still posted and labels the issue"
else
  bad "needs-scope control: regular content is still posted and labels the issue" \
      "Ops: $(tr '\n' '|' < "$OPS" | cut -c1-700); output: $(tr '\n' '|' <<<"$OUT5" | cut -c1-400)"
fi
if [ -n "$(sentinel_exists "$STATE5" .sana-needs-scope)" ]; then
  bad "needs-scope control: regular sentinel is consumed"
else
  ok "needs-scope control: regular sentinel is consumed"
fi

# RUN 6 -- control: a regular .sana-blocked-capability with the same content.
SKEL6="$(new_skel "$WORK/run6")"; STATE6="$WORK/state6"
OUT6="$(start_case 6 ASK-935 "$SKEL6" "$STATE6")"
assert_dispatched ASK-935 "$OUT6"
if grep '"op": "commentCreate"' "$OPS" | grep 'ASK-935' | grep -q "$PRIVATE" \
   && grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-935' | grep -q 'lid-blocked-capability'; then
  ok "blocked-capability control: regular content is still posted and labels the issue"
else
  bad "blocked-capability control: regular content is still posted and labels the issue" \
      "Ops: $(tr '\n' '|' < "$OPS" | cut -c1-700); output: $(tr '\n' '|' <<<"$OUT6" | cut -c1-400)"
fi
if [ -n "$(sentinel_exists "$STATE6" .sana-blocked-capability)" ]; then
  bad "blocked-capability control: regular sentinel is consumed"
else
  ok "blocked-capability control: regular sentinel is consumed"
fi

# RUN 7 -- the .sana-already-done symlink cannot be unlinked.
SKEL7="$(new_skel "$WORK/run7")"; STATE7="$WORK/state7"
OUT7="$(start_case 7 ASK-936 "$SKEL7" "$STATE7")"
assert_dispatched ASK-936 "$OUT7"
assert_failed_unlink_not_read "already-done failed unlink" ASK-936 "$STATE7" "$OUT7"
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-936' | grep -q 'sid-done'; then
  bad "already-done failed unlink: does not move the issue to Done"
else
  ok "already-done failed unlink: does not move the issue to Done"
fi

# RUN 8 -- the .sana-needs-scope symlink cannot be unlinked.
SKEL8="$(new_skel "$WORK/run8")"; STATE8="$WORK/state8"
OUT8="$(start_case 8 ASK-937 "$SKEL8" "$STATE8")"
assert_dispatched ASK-937 "$OUT8"
assert_failed_unlink_not_read "needs-scope failed unlink" ASK-937 "$STATE8" "$OUT8"
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-937' | grep -q 'lid-needs-scope'; then
  bad "needs-scope failed unlink: does not apply the needs-scope label"
else
  ok "needs-scope failed unlink: does not apply the needs-scope label"
fi

# RUN 9 -- the .sana-blocked-capability symlink cannot be unlinked.
SKEL9="$(new_skel "$WORK/run9")"; STATE9="$WORK/state9"
OUT9="$(start_case 9 ASK-938 "$SKEL9" "$STATE9")"
assert_dispatched ASK-938 "$OUT9"
assert_failed_unlink_not_read "blocked-capability failed unlink" ASK-938 "$STATE9" "$OUT9"
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-938' | grep -q 'lid-blocked-capability'; then
  bad "blocked-capability failed unlink: does not apply the blocked label"
else
  ok "blocked-capability failed unlink: does not apply the blocked label"
fi

# RUN 10 -- the Codex capability sentinel is a symlink.
SKEL10="$(new_skel "$WORK/run10")"; STATE10="$WORK/state10"
OUT10="$(start_case 10 ASK-939 "$SKEL10" "$STATE10")"
assert_dispatched ASK-939 "$OUT10"
assert_codex_symlink_not_read ASK-939 "$STATE10" "$OUT10"

# RUN 11 -- control: a regular Codex capability sentinel with the same content.
SKEL11="$(new_skel "$WORK/run11")"; STATE11="$WORK/state11"
OUT11="$(start_case 11 ASK-940 "$SKEL11" "$STATE11")"
assert_dispatched ASK-940 "$OUT11"
if grep '"op": "commentCreate"' "$OPS" | grep 'ASK-940' | grep -q "$CODEX_PRIVATE"; then
  ok "codex-capability control: regular content is still posted"
else
  bad "codex-capability control: regular content is still posted" \
      "Ops: $(tr '\n' '|' < "$OPS" | cut -c1-700); output: $(tr '\n' '|' <<<"$OUT11" | cut -c1-400)"
fi
if [ -n "$(sentinel_exists "$STATE11" .codex-blocked-capability)" ]; then
  bad "codex-capability control: regular sentinel is consumed"
else
  ok "codex-capability control: regular sentinel is consumed"
fi

# RUN 12 -- .sana-already-done as a hard link.
SKEL12="$(new_skel "$WORK/run12")"; STATE12="$WORK/state12"
OUT12="$(start_case 12 ASK-941 "$SKEL12" "$STATE12")"
assert_dispatched ASK-941 "$OUT12"
assert_link_not_read "already-done" ASK-941 .sana-already-done "$STATE12" "$OUT12" "hard link"

# RUN 13 -- .sana-needs-scope as a hard link.
SKEL13="$(new_skel "$WORK/run13")"; STATE13="$WORK/state13"
OUT13="$(start_case 13 ASK-942 "$SKEL13" "$STATE13")"
assert_dispatched ASK-942 "$OUT13"
assert_link_not_read "needs-scope" ASK-942 .sana-needs-scope "$STATE13" "$OUT13" "hard link"
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-942' | grep -q 'lid-needs-scope'; then
  bad "needs-scope: hard link does not apply the needs-scope label"
else
  ok "needs-scope: hard link does not apply the needs-scope label"
fi

# RUN 14 -- .sana-blocked-capability as a hard link.
SKEL14="$(new_skel "$WORK/run14")"; STATE14="$WORK/state14"
OUT14="$(start_case 14 ASK-943 "$SKEL14" "$STATE14")"
assert_dispatched ASK-943 "$OUT14"
assert_link_not_read "blocked-capability" ASK-943 .sana-blocked-capability "$STATE14" "$OUT14" "hard link"
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-943' | grep -q 'lid-blocked-capability'; then
  bad "blocked-capability: hard link does not apply the blocked label"
else
  ok "blocked-capability: hard link does not apply the blocked label"
fi

# RUN 15 -- the Codex capability sentinel is a hard link.
SKEL15="$(new_skel "$WORK/run15")"; STATE15="$WORK/state15"
OUT15="$(start_case 15 ASK-944 "$SKEL15" "$STATE15")"
assert_dispatched ASK-944 "$OUT15"
assert_codex_link_not_read ASK-944 "$STATE15" "$OUT15" "hard link"

# RUN 16 -- the .sana-already-done hard link cannot be unlinked.
SKEL16="$(new_skel "$WORK/run16")"; STATE16="$WORK/state16"
OUT16="$(start_case 16 ASK-945 "$SKEL16" "$STATE16")"
assert_dispatched ASK-945 "$OUT16"
assert_failed_unlink_not_read "already-done failed unlink" ASK-945 "$STATE16" "$OUT16"
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-945' | grep -q 'sid-done'; then
  bad "already-done failed unlink hard link: does not move the issue to Done"
else
  ok "already-done failed unlink hard link: does not move the issue to Done"
fi

# RUN 17 -- the .sana-needs-scope hard link cannot be unlinked.
SKEL17="$(new_skel "$WORK/run17")"; STATE17="$WORK/state17"
OUT17="$(start_case 17 ASK-946 "$SKEL17" "$STATE17")"
assert_dispatched ASK-946 "$OUT17"
assert_failed_unlink_not_read "needs-scope failed unlink" ASK-946 "$STATE17" "$OUT17"
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-946' | grep -q 'lid-needs-scope'; then
  bad "needs-scope failed unlink hard link: does not apply the needs-scope label"
else
  ok "needs-scope failed unlink hard link: does not apply the needs-scope label"
fi

# RUN 18 -- the .sana-blocked-capability hard link cannot be unlinked.
SKEL18="$(new_skel "$WORK/run18")"; STATE18="$WORK/state18"
OUT18="$(start_case 18 ASK-947 "$SKEL18" "$STATE18")"
assert_dispatched ASK-947 "$OUT18"
assert_failed_unlink_not_read "blocked-capability failed unlink" ASK-947 "$STATE18" "$OUT18"
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-947' | grep -q 'lid-blocked-capability'; then
  bad "blocked-capability failed unlink hard link: does not apply the blocked label"
else
  ok "blocked-capability failed unlink hard link: does not apply the blocked label"
fi

echo "  $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]