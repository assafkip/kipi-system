#!/usr/bin/env bash
# ASK-4947 review round 1: the order close converges, but only through one
# serialized, allowlisted, retryable transaction, and a failed disarm is reported.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
CONV="$ROOT/q-system/.q-system/scripts/converge.sh"
[ -f "$CONV" ] || { echo "converge.sh missing at $CONV"; exit 2; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FAILS=0
fail() { echo "  FAIL: $1" >&2; FAILS=$((FAILS + 1)); }
ok()   { echo "  ok: $1"; }
replace() {  # replace <file> <sed-expression>; portable in-place edit
  local file="$1" expr="$2" tmp
  tmp="$(mktemp "${TMPDIR:-/tmp}/kipi-test-edit.XXXXXX")" || exit 2
  if sed "$expr" "$file" > "$tmp"; then cat "$tmp" > "$file"; else rm -f -- "$tmp"; return 1; fi
  rm -f -- "$tmp"
}

mkdir -p "$WORK/bin"
export PATH="$WORK/bin:$PATH"
cat > "$WORK/bin/gh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE_GHLOG"
case "$*" in
  "pr list"*) cat "$FAKE_PR_FILE" 2>/dev/null ;;
  "pr view "*"--json autoMergeRequest"*) cat "$FAKE_ARMED_FILE" 2>/dev/null ;;
  "pr view "*"--json number,headRefOid,headRefName,title,body"*)
    echo '{"number": 999, "headRefOid": "feedface", "headRefName": "sana/ask-999", "title": "t", "body": ""}' ;;
  "api --paginate "*"/files"*)
    [ -n "${FAKE_ORDER_FILE:-}" ] && printf 'modified\t%s\n' "$FAKE_ORDER_FILE" ; : ;;
  "api repos/"*"/contents/.prd-os/issues?"*)
    [ -n "${FAKE_ORDER_FILE:-}" ] && basename "$FAKE_ORDER_FILE" ; : ;;
  "api -H "*"contents/.prd-os/issues/"*)
    if [ -n "${FAKE_ORDER_FILE:-}" ]; then
      name="${FAKE_ORDER_FILE##*/}"
      case "$*" in
        *"contents/.prd-os/issues/$name"*)
          printf -- '---\nid: %s\nstatus: %s\n---\n' "${name%.md}" "$(cat "$FAKE_ORDER_STATUS_FILE")" ;;
      esac
    fi ;;
  "api repos/"*"/commits/"*"/statuses")
    sha="${2#*commits/}"; sha="${sha%%/statuses*}"
    if [ -f "${FAKE_STATUS_DIR:-/nonexistent}/$sha.json" ]; then cat "${FAKE_STATUS_DIR:-/nonexistent}/$sha.json"; else echo '[]'; fi ;;
  "api -X POST "*"/statuses/"*)
    printf '%s\n' "$*" >> "${FAKE_STATUS_POSTS:-/dev/null}" ;;
  "pr view"*)
    cat "$FAKE_SHA_FILE" 2>/dev/null ;;
  "pr merge --disable-auto"*)
    RC="$(cat "$FAKE_MERGE_RC_FILE" 2>/dev/null || echo 0)"
    if [ "$RC" = "0" ]; then echo false > "$FAKE_ARMED_FILE"; exit 0; fi
    echo "STUB-REFUSAL: simulated network refusal" >&2
    exit "$RC" ;;
  "pr merge"*)
    RC="$(cat "$FAKE_MERGE_RC_FILE" 2>/dev/null || echo 0)"
    if [ "$RC" = "0" ]; then echo true > "$FAKE_ARMED_FILE"; exit 0; fi
    echo "STUB-REFUSAL: simulated network refusal" >&2
    exit "$RC" ;;
esac
exit 0
EOF
chmod +x "$WORK/bin/gh"
cat > "$WORK/bin/pagesink" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE_PAGES"
EOF
chmod +x "$WORK/bin/pagesink"
cat > "$WORK/bin/fake-order-runner" <<'PY'
#!/usr/bin/env python3
import hashlib, json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path

args = sys.argv[1:]
cmd = ""
i = 0
while i < len(args):
    if args[i] == "--repo-root":
        i += 2
        continue
    cmd = args[i]
    break
with open(os.environ["FAKE_ORDER_RUNNER_LOG"], "a") as fh:
    fh.write(cmd + "\n")
if cmd in ("load", "import-review", "triage"):
    sys.exit(0)
if cmd == "verify":
    if os.environ.get("FAKE_ORDER_REQUIRED_RED") == "1":
        print("check FAILED (rc=1): fake required check", file=sys.stderr)
        sys.exit(2)
    sys.exit(0)
if cmd == "close":
    barrier = os.environ.get("FAKE_ORDER_BARRIER_DIR")
    if barrier:
        d = Path(barrier)
        d.mkdir(parents=True, exist_ok=True)
        (d / ("arrived-%d" % os.getpid())).write_text("x")
        deadline = time.time() + 20
        while time.time() < deadline:
            if (d / "release").exists() or len(list(d.glob("arrived-*"))) >= 2:
                break
            time.sleep(0.05)
    tree = Path(os.environ["FAKE_ORDER_TREE"])
    spec = tree / ".prd-os/issues/ASK-999.md"
    spec.write_text(spec.read_text().replace("status: in-progress", "status: closed", 1))
    Path(os.environ["FAKE_ORDER_STATUS_FILE"]).write_text("closed")
    head = os.popen("git -C '%s' rev-parse HEAD" % tree).read().strip()
    row = json.dumps({"issue_id": "ASK-999", "closed_at": datetime.now(timezone.utc).isoformat(),
                      "commit_sha": head})
    if os.environ.get("FAKE_ORDER_LEGACY_LEDGER") == "1":
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "ledger_fragments", os.environ["FAKE_LEDGER_FRAGMENTS"])
        ledger_fragments = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger_fragments)
        ledger_fragments.append_line(tree / ".prd-os/receipts.jsonl", row, kind="receipt")
    else:
        stamp = hashlib.sha256(("%d-%d" % (os.getpid(), time.time_ns())).encode()).hexdigest()[:16]
        frag = tree / (".prd-os/receipts.d/20261225T000000000000Z-receipt-%s.jsonl" % stamp)
        frag.parent.mkdir(parents=True, exist_ok=True)
        frag.write_text(row + "\n")
    sys.exit(0)
sys.exit(2)
PY
chmod +x "$WORK/bin/fake-order-runner"

make_repo() {  # make_repo <dir> <origin> <tree>
  git init --bare -q "$2"
  git init -q -b main "$1"
  git -C "$1" config user.email t@t.co
  git -C "$1" config user.name t
  mkdir -p "$1/.prd-os/issues"
  printf '%s\n' '---' 'id: ASK-999' 'status: in-progress' 'title: Order left open' \
    'allowed_files:' '  - README.md' 'required_checks:' '  - "true"' \
    'disallowed_files: []' 'work_order: stated' '---' '- [ ] close it' > "$1/.prd-os/issues/ASK-999.md"
  echo hi > "$1/README.md"
  echo 'print("reviewed")' > "$1/source.py"
  git -C "$1" add -A
  git -C "$1" commit -qm init
  git -C "$1" remote add origin "$2"
  git -C "$1" push -q -u origin main
  git -C "$1" worktree add -q -b sana/ask-999 "$3"
  git -C "$3" push -q -u origin sana/ask-999
}

seed_legacy_ledger() {  # seed_legacy_ledger <ignored|unignored>
  local dir="$CASE/tree" mode="$1"
  if [ "$mode" = unignored ]; then
    printf '*.jsonl\n!.prd-os/receipts.jsonl\n' > "$dir/.gitignore"
  else
    printf '*.jsonl\n' > "$dir/.gitignore"
  fi
  mkdir -p "$dir/.prd-os"
  printf '%s\n' '{"issue_id":"ASK-001","closed_at":"2026-01-01T00:00:00+00:00","commit_sha":"deadbeef"}' \
    > "$dir/.prd-os/receipts.jsonl"
  git -C "$dir" add -- .gitignore
  git -C "$dir" add -f -- .prd-os/receipts.jsonl
  git -C "$dir" commit -qm "track the legacy receipt ledger"
  git -C "$dir" push -q origin sana/ask-999
}

check_legacy_delivery() {  # check_legacy_delivery <case-name> <pr>
  local name="$1" pr="$2" origin_order origin_receipts close_paths delta
  origin_order="$(git --git-dir="$CASE/origin.git" show sana/ask-999:.prd-os/issues/ASK-999.md)"
  case "$origin_order" in
    *"status: closed"*) ;;
    *) fail "$name: origin does not read closed: $origin_order" ;;
  esac
  origin_receipts="$(git --git-dir="$CASE/origin.git" show sana/ask-999:.prd-os/receipts.jsonl)"
  case "$origin_receipts" in
    *'"issue_id": "ASK-999"'*) ;;
    *) fail "$name: the delivered legacy ledger holds no close row: $origin_receipts" ;;
  esac
  case "$origin_receipts" in
    *'"issue_id":"ASK-001"'*) ;;
    *) fail "$name: the delivered legacy ledger lost its old rows: $origin_receipts" ;;
  esac
  close_paths="$(git -C "$CASE/tree" diff --name-only HEAD~1 HEAD)"
  case "$close_paths" in
    *.prd-os/receipts.jsonl*) ;;
    *) fail "$name: the close commit does not hold the legacy ledger: $close_paths" ;;
  esac
  case "$close_paths" in
    *.prd-os/receipts.d/*) fail "$name: the fallback close also wrote a fragment: $close_paths" ;;
  esac
  delta="$(python3 "$ROOT/q-system/.q-system/scripts/order-close-delta.py" "$CASE/tree" \
    "$(git -C "$CASE/tree" rev-parse HEAD~1)" "$(git -C "$CASE/tree" rev-parse HEAD)")"
  [ "$delta" = "order-close ASK-999" ] \
    || fail "$name: the delivered legacy close cannot carry its approval: $delta"
  if [ -n "${FAKE_STATUS_POSTS:-}" ]; then check_carry_posted "$name"; fi
}

new_case() {  # new_case <name>
  CASE="$WORK/$1"
  mkdir -p "$CASE/state/pr-reviews"
  export KIPI_STATE_DIR="$CASE/state"
  export FAKE_PR_FILE="$CASE/pr" FAKE_SHA_FILE="$CASE/sha" FAKE_GHLOG="$CASE/gh.log"
  export FAKE_ARMED_FILE="$CASE/armed" FAKE_MERGE_RC_FILE="$CASE/merge-rc" FAKE_PAGES="$CASE/pages"
  export FAKE_ORDER_TREE="$CASE/tree" FAKE_ORDER_RUNNER_LOG="$CASE/runner.log"
  export FAKE_ORDER_STATUS_FILE="$CASE/order-status" FAKE_ORDER_FILE=".prd-os/issues/ASK-999.md"
  export FAKE_ORDER_REQUIRED_RED=0
  export FAKE_ORDER_LEGACY_LEDGER=0 FAKE_LEDGER_FRAGMENTS="$ROOT/plugins/kipi-dsse/scripts/ledger_fragments.py"
  unset FAKE_ORDER_BARRIER_DIR KIPI_DISPATCH_TARGETS FAKE_STATUS_DIR FAKE_STATUS_POSTS
  : > "$FAKE_GHLOG"; : > "$FAKE_PAGES"; : > "$FAKE_ORDER_RUNNER_LOG"
  echo false > "$FAKE_ARMED_FILE"; echo 0 > "$FAKE_MERGE_RC_FILE"
}

enable_carry_check() {  # enable_carry_check: the close's parent has a live approval to carry
  mkdir -p "$CASE/statuses"
  : > "$CASE/status-posts"
  local head
  head="$(git -C "$CASE/tree" rev-parse HEAD)"
  printf '[{"context":"kipi/reviewer-approved","state":"success","description":"APPROVE"}]\n' \
    > "$CASE/statuses/$head.json"
  python3 - "$CASE/repo" "$CASE/dispatch-targets.json" <<'PY'
import json, os, sys
with open(sys.argv[2], "w") as fh:
    json.dump([{"path": os.path.realpath(sys.argv[1]),
                "dispatch": {"expected_remote": "git@github.com:o/r.git"}}], fh)
PY
  export KIPI_DISPATCH_TARGETS="$CASE/dispatch-targets.json"
  export FAKE_STATUS_DIR="$CASE/statuses" FAKE_STATUS_POSTS="$CASE/status-posts"
}

check_carry_posted() {  # check_carry_posted <case-name>
  local name="$1" close_sha
  close_sha="$(git -C "$CASE/tree" rev-parse HEAD)"
  grep -q -- "-X POST repos/o/r/statuses/$close_sha" "$FAKE_STATUS_POSTS" \
    || fail "$name: no carried reviewer status on the close $close_sha: $(cat "$FAKE_STATUS_POSTS")"
  grep -q -- '-f state=success' "$FAKE_STATUS_POSTS" \
    || fail "$name: the carried status is not a success: $(cat "$FAKE_STATUS_POSTS")"
  grep -q 'order-close delta' "$FAKE_STATUS_POSTS" \
    || fail "$name: the carry does not name the order-close proof: $(cat "$FAKE_STATUS_POSTS")"
  grep -q 'not carrying' "$CASE/out" \
    && fail "$name: the close still used a carry that refused it: $(cat "$CASE/out")"
  if [ "$FAILS" = "0" ]; then ok "$name: the order-changing close carries its approval"; fi
}

set_pr() {  # set_pr <pr>
  local slug key
  echo "$1" > "$FAKE_PR_FILE"
  echo "sha-$1" > "$FAKE_SHA_FILE"
  slug="$(bash -c '. "$1/q-system/.q-system/scripts/repo-slug-lib.sh"; slug_for_repo "$2" "$1/instance-registry.json"' _ "$ROOT" "$CASE/repo" 2>/dev/null)"
  key="$(bash -c '. "$1/q-system/.q-system/scripts/repo-slug-lib.sh"; artifact_key "$2" "$3"' _ "$ROOT" "$slug" "$1" 2>/dev/null)"
  printf '{"pr":%s,"issue":"ASK-999","verdict":"APPROVE WITH NITS","head_sha":"sha-%s","ts":"2026-12-25T00:00:00Z"}\n' \
    "$1" "$1" > "$KIPI_STATE_DIR/pr-reviews/$key.verdict.json"
}

am_record() {
  local repo="$1" pr="$2" slug key
  slug="$(bash -c '. "$1/q-system/.q-system/scripts/repo-slug-lib.sh"; slug_for_repo "$2" "$1/instance-registry.json"' _ "$ROOT" "$repo" 2>/dev/null)"
  key="$(bash -c '. "$1/q-system/.q-system/scripts/repo-slug-lib.sh"; artifact_key "$2" "$3"' _ "$ROOT" "$slug" "$pr" 2>/dev/null)"
  printf '%s/pr-reviews/%s.automerge' "$KIPI_STATE_DIR" "$key"
}

run_converge() {  # run_converge <repo> <pr> <out>
  set_pr "$2"
  set +e
  KIPI_TARGET_REPO="$1" KIPI_CONVERGE_WORKER=/usr/bin/true KIPI_NOTIFY="$WORK/bin/pagesink" \
  KIPI_CONVERGE_ORDER_RUNNER="$WORK/bin/fake-order-runner" \
    bash "$CONV" --issue ASK-999 --max-rounds 1 > "$3" 2>&1
  RC=$?
  set -e
}
set -e

# stale_origin_closed <commit-subject>
# The local branch holds a close and the tracking ref still points at it, but origin was
# force-pushed back to its in-progress parent and the remote is now unreachable. A failed
# fetch must not let the cached tracking ref certify delivery.
stale_origin_closed() {
  local subject="$1" closed_sha
  echo closed > "$FAKE_ORDER_STATUS_FILE"
  replace "$CASE/tree/.prd-os/issues/ASK-999.md" 's/^status: in-progress$/status: closed/'
  git -C "$CASE/tree" add -- .prd-os/issues/ASK-999.md
  git -C "$CASE/tree" commit -qm "$subject"
  git -C "$CASE/tree" push -q origin sana/ask-999
  closed_sha="$(git -C "$CASE/tree" rev-parse HEAD)"
  git -C "$CASE/tree" reset -q --hard "$closed_sha^"
  git -C "$CASE/tree" push -q -f origin sana/ask-999
  git -C "$CASE/tree" update-ref refs/remotes/origin/sana/ask-999 "$closed_sha"
  git -C "$CASE/tree" reset -q --hard "$closed_sha"
  git -C "$CASE/tree" remote set-url origin "$CASE/unreachable-origin.git"
}

# 1. A pre-staged unrelated path must not enter the close commit or the push.
new_case staged
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
echo in-progress > "$FAKE_ORDER_STATUS_FILE"
printf 'print("UNREVIEWED STAGED EDIT")\n' > "$CASE/tree/source.py"
git -C "$CASE/tree" add -- source.py
run_converge "$CASE/repo" 203 "$CASE/out"
[ "$RC" = "1" ] || fail "staged: converge rc=$RC, expected 1: $(cat "$CASE/out")"
close_paths="$(git -C "$CASE/tree" diff --name-only HEAD~1 HEAD)"
case "$close_paths" in
  *source.py*) fail "staged: the close commit holds an unrelated pre-staged path: $close_paths" ;;
esac
origin_source="$(git --git-dir="$CASE/origin.git" show sana/ask-999:source.py)"
[ "$origin_source" = 'print("reviewed")' ] || fail "staged: origin gained the unreviewed edit: $origin_source"
staged_left="$(git -C "$CASE/tree" diff --cached --name-only)"
case "$staged_left" in
  *source.py*) fail "staged: the unrelated path is still staged after the close: $staged_left" ;;
esac
if [ "$FAILS" = "0" ]; then ok "pre-staged unrelated work stays out of the close"; fi

# 1b. A pre-staged receipt fragment this close did not write is also unrelated work. The
# allowlist says what a close MAY hold; it does not prove this close produced the file.
new_case staged_receipt
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
echo in-progress > "$FAKE_ORDER_STATUS_FILE"
mkdir -p "$CASE/tree/.prd-os/receipts.d"
printf '%s\n' '{"issue_id":"ASK-OTHER","closed_at":"2026-12-25T00:00:00+00:00","commit_sha":"deadbeef"}' \
  > "$CASE/tree/.prd-os/receipts.d/20261225T000000000000Z-receipt-staged.jsonl"
git -C "$CASE/tree" add -- .prd-os/receipts.d/20261225T000000000000Z-receipt-staged.jsonl
enable_carry_check
run_converge "$CASE/repo" 207 "$CASE/out"
[ "$RC" = "1" ] || fail "staged-receipt: converge rc=$RC, expected 1: $(cat "$CASE/out")"
close_paths="$(git -C "$CASE/tree" diff --name-only HEAD~1 HEAD)"
case "$close_paths" in
  *receipt-staged*) fail "staged-receipt: the close commit holds an unrelated pre-staged receipt: $close_paths" ;;
esac
case "$close_paths" in
  *.prd-os/receipts.d/*) ;;
  *) fail "staged-receipt: the close's own receipt is missing from the commit: $close_paths" ;;
esac
git --git-dir="$CASE/origin.git" show sana/ask-999:.prd-os/receipts.d/20261225T000000000000Z-receipt-staged.jsonl >/dev/null 2>&1 \
  && fail "staged-receipt: origin gained the unrelated pre-staged receipt"
staged_left="$(git -C "$CASE/tree" diff --cached --name-only)"
case "$staged_left" in
  *receipt-staged*) fail "staged-receipt: the unrelated receipt is still staged after the close: $staged_left" ;;
esac
check_carry_posted staged-receipt
if [ "$FAILS" = "0" ]; then ok "a pre-staged receipt the close did not write stays out of it"; fi

# 2. Two converges at once must produce one close, not a two-receipt commit.
new_case race
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
echo in-progress > "$FAKE_ORDER_STATUS_FILE"
printf 'armed\n' > "$(am_record "$CASE/repo" 204)"
export FAKE_ORDER_BARRIER_DIR="$CASE/barrier"
mkdir -p "$FAKE_ORDER_BARRIER_DIR"
set_pr 204
KIPI_TARGET_REPO="$CASE/repo" KIPI_CONVERGE_WORKER=/usr/bin/true KIPI_NOTIFY="$WORK/bin/pagesink" \
KIPI_CONVERGE_ORDER_RUNNER="$WORK/bin/fake-order-runner" \
  bash "$CONV" --issue ASK-999 --max-rounds 1 > "$CASE/a.out" 2>&1 &
PID_A=$!
for _ in $(seq 1 100); do
  [ "$(find "$FAKE_ORDER_BARRIER_DIR" -name 'arrived-*' 2>/dev/null | wc -l | tr -d ' ')" -ge 1 ] && break
  sleep 0.05
done
KIPI_TARGET_REPO="$CASE/repo" KIPI_CONVERGE_WORKER=/usr/bin/true KIPI_NOTIFY="$WORK/bin/pagesink" \
KIPI_CONVERGE_ORDER_RUNNER="$WORK/bin/fake-order-runner" \
  bash "$CONV" --issue ASK-999 --max-rounds 1 > "$CASE/b.out" 2>&1 &
PID_B=$!
for _ in $(seq 1 100); do
  [ "$(find "$FAKE_ORDER_BARRIER_DIR" -name 'arrived-*' 2>/dev/null | wc -l | tr -d ' ')" -ge 2 ] && break
  sleep 0.05
done
touch "$FAKE_ORDER_BARRIER_DIR/release"
set +e
wait "$PID_A"; RC_A=$?
wait "$PID_B"; RC_B=$?
set -e
unset FAKE_ORDER_BARRIER_DIR
close_calls="$(grep -c '^close$' "$FAKE_ORDER_RUNNER_LOG" || true)"
[ "$close_calls" = "1" ] || fail "race: the runner closed the order $close_calls times, expected once"
git -C "$CASE/tree" fetch -q origin sana/ask-999 2>/dev/null || true
receipts="$(git -C "$CASE/tree" ls-tree -r --name-only FETCH_HEAD -- .prd-os/receipts.d 2>/dev/null | wc -l | tr -d ' ')"
[ "$receipts" = "1" ] || fail "race: origin carries $receipts close receipts, expected 1"
delta="$(python3 "$ROOT/q-system/.q-system/scripts/order-close-delta.py" "$CASE/tree" \
  "$(git -C "$CASE/tree" rev-parse FETCH_HEAD~1)" "$(git -C "$CASE/tree" rev-parse FETCH_HEAD)")"
[ "$delta" = "order-close ASK-999" ] || fail "race: the close commit is not one approval can cross: $delta"
if [ "$FAILS" = "0" ]; then ok "two concurrent converges serialize into one close"; fi

# 3. A push that fails once must be retried on the next run, not skipped because
# the local order already reads closed.
new_case retry
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
echo in-progress > "$FAKE_ORDER_STATUS_FILE"
printf 'armed\n' > "$(am_record "$CASE/repo" 205)"
cat > "$CASE/origin.git/hooks/pre-receive" <<'EOF'
#!/bin/sh
while read -r old new ref; do
  case "$ref" in
    refs/heads/sana/ask-999)
      if [ ! -f "$FAKE_PUSH_FAIL_MARKER" ]; then
        : > "$FAKE_PUSH_FAIL_MARKER"
        echo "simulated offline push" >&2
        exit 1
      fi ;;
  esac
done
exit 0
EOF
chmod +x "$CASE/origin.git/hooks/pre-receive"
export FAKE_PUSH_FAIL_MARKER="$CASE/push-failed"
run_converge "$CASE/repo" 205 "$CASE/first.out"
[ "$RC" = "1" ] || fail "retry: first converge rc=$RC, expected 1"
first_close_calls="$(grep -c '^close$' "$FAKE_ORDER_RUNNER_LOG" || true)"
[ "$first_close_calls" = "1" ] || fail "retry: first run closed $first_close_calls times"
git --git-dir="$CASE/origin.git" show sana/ask-999:.prd-os/issues/ASK-999.md | grep -q '^status: closed$' \
  && fail "retry: the first push unexpectedly reached origin"
run_converge "$CASE/repo" 205 "$CASE/second.out"
[ "$RC" = "1" ] || fail "retry: second converge rc=$RC, expected 1"
git --git-dir="$CASE/origin.git" show sana/ask-999:.prd-os/issues/ASK-999.md | grep -q '^status: closed$' \
  || fail "retry: the second run did not deliver the local close to origin"
second_close_calls="$(grep -c '^close$' "$FAKE_ORDER_RUNNER_LOG" || true)"
[ "$second_close_calls" = "1" ] || fail "retry: the second run re-ran the close instead of delivering it"
unset FAKE_PUSH_FAIL_MARKER
if [ "$FAILS" = "0" ]; then ok "a failed close push is delivered on the next run"; fi

# 4. A failed disarm must not be overwritten with "auto-merge was not armed".
new_case disarm
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
echo in-progress > "$FAKE_ORDER_STATUS_FILE"
printf 'armed\n' > "$(am_record "$CASE/repo" 206)"
echo 1 > "$FAKE_MERGE_RC_FILE"
echo true > "$FAKE_ARMED_FILE"
export FAKE_ORDER_REQUIRED_RED=1
run_converge "$CASE/repo" 206 "$CASE/out"
export FAKE_ORDER_REQUIRED_RED=0
[ "$RC" = "1" ] || fail "disarm: converge rc=$RC, expected 1"
grep -q 'STUB-REFUSAL' "$FAKE_PAGES" || fail "disarm: the page lost the failed disarm's own error: $(cat "$FAKE_PAGES")"
grep -q 'auto-merge was not armed' "$FAKE_PAGES" \
  && fail "disarm: GitHub is still armed but the page says it was not: $(cat "$FAKE_PAGES")"
grep -Eq 'STILL ARMED|could not be confirmed off' "$FAKE_PAGES" \
  || fail "disarm: the page does not say the arm state is unconfirmed: $(cat "$FAKE_PAGES")"
if [ "$FAILS" = "0" ]; then ok "a failed disarm is reported, never overwritten"; fi

# 5. A refused close commit must not turn the next run into a false success. The first run's
# hook refusal leaves the runner's closed outputs uncommitted; a retry must hold the PR, not
# arm it over an order that origin still reads as in-progress.
new_case refused_retry
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
echo in-progress > "$FAKE_ORDER_STATUS_FILE"
cat > "$CASE/repo/.git/hooks/pre-commit" <<EOF
#!/bin/sh
if [ ! -f "$CASE/hook-fired" ]; then
  : > "$CASE/hook-fired"
  echo "refusing the first close commit" >&2
  exit 1
fi
exit 0
EOF
chmod +x "$CASE/repo/.git/hooks/pre-commit"
run_converge "$CASE/repo" 208 "$CASE/first.out"
[ "$RC" = "1" ] || fail "refused-retry: first converge rc=$RC, expected 1: $(cat "$CASE/first.out")"
[ "$(git -C "$CASE/tree" log -1 --pretty=%s)" = "init" ] \
  || fail "refused-retry: the refused close still committed: $(git -C "$CASE/tree" log -1 --pretty=%s)"
: > "$FAKE_PAGES"
run_converge "$CASE/repo" 208 "$CASE/second.out"
[ "$RC" = "1" ] || fail "refused-retry: second converge rc=$RC, expected 1: $(cat "$CASE/second.out")"
[ "$(git -C "$CASE/tree" log -1 --pretty=%s)" = "init" ] \
  || fail "refused-retry: the retry committed the refused close instead of holding it"
git --git-dir="$CASE/origin.git" show sana/ask-999:.prd-os/issues/ASK-999.md | grep -q '^status: in-progress$' \
  || fail "refused-retry: origin gained a close that was never committed"
[ "$(cat "$FAKE_ARMED_FILE")" = "false" ] \
  || fail "refused-retry: the retry armed over an undelivered close"
grep -q 'approved and auto-merge armed' "$FAKE_PAGES" \
  && fail "refused-retry: the retry armed over an undelivered close: $(cat "$FAKE_PAGES")"
grep -Eq 'close commit was refused|previous close commit was refused' "$FAKE_PAGES" \
  || fail "refused-retry: the page does not say why the close is held: $(cat "$FAKE_PAGES")"
if [ "$FAILS" = "0" ]; then ok "a refused close is held, never armed as a false success"; fi

# 6. Pre-staged content in the same file the runner rewrites must stay out of the close. The
# path is allowlisted, so only a blob-level separation of the runner's change can keep it out.
new_case same_file
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
echo in-progress > "$FAKE_ORDER_STATUS_FILE"
replace "$CASE/tree/.prd-os/issues/ASK-999.md" 's/^title: Order left open$/title: PRE-STAGED UNREVIEWED/'
git -C "$CASE/tree" add -- .prd-os/issues/ASK-999.md
run_converge "$CASE/repo" 209 "$CASE/out"
[ "$RC" = "1" ] || fail "same-file: converge rc=$RC, expected 1: $(cat "$CASE/out")"
close_title="$(git -C "$CASE/tree" show HEAD:.prd-os/issues/ASK-999.md)"
printf '%s' "$close_title" | grep -q '^title: Order left open$' \
  || fail "same-file: the close did not keep the reviewed title: $close_title"
printf '%s' "$close_title" | grep -q 'PRE-STAGED' \
  && fail "same-file: the close committed pre-staged content: $close_title"
origin_title="$(git --git-dir="$CASE/origin.git" show sana/ask-999:.prd-os/issues/ASK-999.md)"
printf '%s' "$origin_title" | grep -q 'PRE-STAGED' \
  && fail "same-file: origin gained pre-staged content: $origin_title"
printf '%s' "$close_title" | grep -q '^status: closed$' \
  || fail "same-file: the close lost the runner's own status change: $close_title"
if [ "$FAILS" = "0" ]; then ok "pre-staged content in a runner-written file stays out of the close"; fi

# 7. An order the ordinary worker flow already closed and pushed must not be mistaken for a
# refused close: the runner did not run, so there are no pending outputs to prove authorship of.
new_case already_closed
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
echo closed > "$FAKE_ORDER_STATUS_FILE"
replace "$CASE/tree/.prd-os/issues/ASK-999.md" 's/^status: in-progress$/status: closed/'
git -C "$CASE/tree" add -- .prd-os/issues/ASK-999.md
git -C "$CASE/tree" commit -qm "ordinary worker closeout"
git -C "$CASE/tree" push -q origin sana/ask-999
run_converge "$CASE/repo" 210 "$CASE/out"
runner_calls="$(grep -c '^close$' "$FAKE_ORDER_RUNNER_LOG" || true)"
[ "$runner_calls" = "0" ] || fail "already-closed: the runner ran $runner_calls time(s), expected 0"
[ "$(cat "$FAKE_ARMED_FILE")" = "true" ] \
  || fail "already-closed: converge did not leave auto-merge armed: $(cat "$FAKE_ARMED_FILE")"
grep -q -- '--disable-auto' "$FAKE_GHLOG" \
  && fail "already-closed: converge disarmed a normally closed order: $(cat "$FAKE_GHLOG")"
grep -q 'approved and auto-merge armed' "$FAKE_PAGES" \
  || fail "already-closed: the page does not say the PR is armed: $(cat "$FAKE_PAGES")"
grep -q 'still open' "$FAKE_PAGES" \
  && fail "already-closed: the page falsely says the order is still open: $(cat "$FAKE_PAGES")"
if [ "$FAILS" = "0" ]; then ok "an already-closed order committed by the worker is not held as a refused close"; fi

# 8. A local close the ordinary worker committed but never pushed is not delivery. A stale
# armed record must not keep auto-merge over an origin that still reads in-progress.
new_case unpushed_close
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
echo closed > "$FAKE_ORDER_STATUS_FILE"
replace "$CASE/tree/.prd-os/issues/ASK-999.md" 's/^status: in-progress$/status: closed/'
git -C "$CASE/tree" add -- .prd-os/issues/ASK-999.md
git -C "$CASE/tree" commit -qm "ordinary worker closeout"
printf 'armed\n' > "$(am_record "$CASE/repo" 211)"
echo true > "$FAKE_ARMED_FILE"
run_converge "$CASE/repo" 211 "$CASE/out"
[ "$RC" = "1" ] || fail "unpushed-close: converge rc=$RC, expected 1: $(cat "$CASE/out")"
runner_calls="$(grep -c '^close$' "$FAKE_ORDER_RUNNER_LOG" || true)"
[ "$runner_calls" = "0" ] || fail "unpushed-close: the runner ran $runner_calls time(s), expected 0"
git --git-dir="$CASE/origin.git" show sana/ask-999:.prd-os/issues/ASK-999.md | grep -q '^status: in-progress$' \
  || fail "unpushed-close: origin no longer reads in-progress"
[ "$(cat "$FAKE_ARMED_FILE")" = "false" ] \
  || fail "unpushed-close: auto-merge stayed armed over an undelivered close"
[ "$(cat "$(am_record "$CASE/repo" 211)")" = "unarmed" ] \
  || fail "unpushed-close: the record does not say unarmed: $(cat "$(am_record "$CASE/repo" 211)")"
grep -q -- '--disable-auto' "$FAKE_GHLOG" \
  || fail "unpushed-close: converge never disarmed the stale arm"
grep -q 'approved and auto-merge armed' "$FAKE_PAGES" \
  && fail "unpushed-close: the page claims an undelivered close is armed: $(cat "$FAKE_PAGES")"
grep -q 'never pushed' "$FAKE_PAGES" \
  || fail "unpushed-close: the page does not say the local close was never pushed: $(cat "$FAKE_PAGES")"
if [ "$FAILS" = "0" ]; then ok "an unpushed worker close is held and disarmed, never reported as delivered"; fi

# 9. A failed fetch must not let a stale remote-tracking ref certify an ordinary worker close
# as delivered: the cached ref says closed while origin was force-pushed back to in-progress.
new_case stale_fetch_worker
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
printf 'armed\n' > "$(am_record "$CASE/repo" 212)"
echo true > "$FAKE_ARMED_FILE"
stale_origin_closed "ordinary worker closeout"
run_converge "$CASE/repo" 212 "$CASE/out"
[ "$RC" = "1" ] || fail "stale-fetch-worker: converge rc=$RC, expected 1: $(cat "$CASE/out")"
[ "$(cat "$FAKE_ARMED_FILE")" = "false" ] \
  || fail "stale-fetch-worker: auto-merge stayed armed over an unconfirmed close"
[ "$(cat "$(am_record "$CASE/repo" 212)")" = "unarmed" ] \
  || fail "stale-fetch-worker: the record does not say unarmed: $(cat "$(am_record "$CASE/repo" 212)")"
grep -q -- '--disable-auto' "$FAKE_GHLOG" \
  || fail "stale-fetch-worker: converge never disarmed the stale arm"
grep -q 'approved and auto-merge armed' "$FAKE_PAGES" \
  && fail "stale-fetch-worker: the page reports a cached close as delivered: $(cat "$FAKE_PAGES")"
grep -q 'not confirmed on origin' "$FAKE_PAGES" \
  || fail "stale-fetch-worker: the page does not say delivery is unconfirmed: $(cat "$FAKE_PAGES")"
if [ "$FAILS" = "0" ]; then ok "a failed fetch cannot certify an ordinary worker close from a stale ref"; fi

# 10. The same stale ref must not satisfy the close-retry delivery path either.
new_case stale_fetch_retry
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
printf 'armed\n' > "$(am_record "$CASE/repo" 213)"
echo true > "$FAKE_ARMED_FILE"
stale_origin_closed "chore(close): ASK-999 is closed by its approved PR"
run_converge "$CASE/repo" 213 "$CASE/out"
[ "$RC" = "1" ] || fail "stale-fetch-retry: converge rc=$RC, expected 1: $(cat "$CASE/out")"
[ "$(cat "$FAKE_ARMED_FILE")" = "false" ] \
  || fail "stale-fetch-retry: auto-merge stayed armed over an unconfirmed close"
[ "$(cat "$(am_record "$CASE/repo" 213)")" = "unarmed" ] \
  || fail "stale-fetch-retry: the record does not say unarmed: $(cat "$(am_record "$CASE/repo" 213)")"
grep -q -- '--disable-auto' "$FAKE_GHLOG" \
  || fail "stale-fetch-retry: converge never disarmed the stale arm"
grep -q 'approved and auto-merge armed' "$FAKE_PAGES" \
  && fail "stale-fetch-retry: the page reports a cached close as delivered: $(cat "$FAKE_PAGES")"
grep -q 'not confirmed on origin' "$FAKE_PAGES" \
  || fail "stale-fetch-retry: the page does not say delivery is unconfirmed: $(cat "$FAKE_PAGES")"
if [ "$FAILS" = "0" ]; then ok "a failed fetch cannot certify a close-retry from a stale ref"; fi

# 11. The fallback writer appends the close row to a tracked .prd-os/receipts.jsonl when
# .gitignore ignores the fragment directory. The pre-close snapshot must see that ignored but
# tracked ledger, or the runner's own append is mistaken for a pre-existing add.
new_case legacy_fallback
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
echo in-progress > "$FAKE_ORDER_STATUS_FILE"
seed_legacy_ledger ignored
enable_carry_check
export FAKE_ORDER_LEGACY_LEDGER=1
run_converge "$CASE/repo" 214 "$CASE/out"
export FAKE_ORDER_LEGACY_LEDGER=0
check_legacy_delivery legacy-fallback 214
if [ "$FAILS" = "0" ]; then ok "an ignored but tracked legacy ledger is delivered and carries"; fi

# 12. The same fallback with the legacy ledger unignored. The close carries the ledger append,
# and order-close-delta must accept that append rather than demand a receipt fragment.
new_case legacy_carry
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
echo in-progress > "$FAKE_ORDER_STATUS_FILE"
seed_legacy_ledger unignored
enable_carry_check
export FAKE_ORDER_LEGACY_LEDGER=1
run_converge "$CASE/repo" 215 "$CASE/out"
export FAKE_ORDER_LEGACY_LEDGER=0
check_legacy_delivery legacy-carry 215
if [ "$FAILS" = "0" ]; then ok "an unignored legacy ledger append carries its approval"; fi

# 13. A close still lands when the live approval cannot be read, but the run must say the
# approval was not carried rather than claim the opposite.
new_case carry_declined
make_repo "$CASE/repo" "$CASE/origin.git" "$CASE/tree"
echo in-progress > "$FAKE_ORDER_STATUS_FILE"
enable_carry_check
head="$(git -C "$CASE/tree" rev-parse HEAD)"
printf '[]\n' > "$CASE/statuses/$head.json"
run_converge "$CASE/repo" 216 "$CASE/out"
[ "$RC" = "1" ] || fail "carry-declined: converge rc=$RC, expected 1: $(cat "$CASE/out")"
origin_order="$(git --git-dir="$CASE/origin.git" show sana/ask-999:.prd-os/issues/ASK-999.md)"
case "$origin_order" in
  *"status: closed"*) ;;
  *) fail "carry-declined: the close itself did not land" ;;
esac
[ -s "$FAKE_STATUS_POSTS" ] && fail "carry-declined: a status was posted without a live approval"
grep -q 'its approval was NOT carried' "$CASE/out" \
  || fail "carry-declined: the page does not say the approval was not carried: $(cat "$CASE/out")"
grep -q 'its approval is carried over the close' "$CASE/out" \
  && fail "carry-declined: the page claims a carry that did not happen: $(cat "$CASE/out")"
if [ "$FAILS" = "0" ]; then ok "a declined carry is reported, never claimed"; fi

if [ "$FAILS" -ne 0 ]; then
  echo "FAIL: $FAILS order-close assertion(s)"
  exit 1
fi
echo "PASS: order close is allowlisted, serialized, retryable and honest about the arm"