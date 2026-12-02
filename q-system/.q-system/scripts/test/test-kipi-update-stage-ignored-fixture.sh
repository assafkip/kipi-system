#!/usr/bin/env bash
# A skeleton-tracked file that the INSTANCE gitignores must still sync (ASK-6192).
#
# stage_q_system_sync git-adds every path the skeleton tracks under q-system/.
# kipi-system #951 added two run_type_baseline *.jsonl fixtures, un-ignored in
# the skeleton's own .gitignore. Every instance .gitignore has *.jsonl, so the
# add exited 1 ("The following paths are ignored") and all 14 instances were
# abandoned with "could not stage q-system sync" from 2026-11-30 on.
#
# Two properties:
#   1. the skeleton-tracked ignored file is committed in the instance;
#   2. force-staging stays scoped to the skeleton list: an instance-only ignored
#      file under q-system/ stays out of the index. A fix that force-adds the
#      whole prefix would pass property 1 and sweep instance data into git.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
PASS=0; FAIL=0
ok()  { echo "PASS: $1"; PASS=$((PASS+1)); }
bad() { echo "FAIL: $1" >&2; FAIL=$((FAIL+1)); }
G() { git -c user.email=t@t.t -c user.name=test -c commit.gpgsign=false "$@"; }

WORK="$(mktemp -d)"
trap 'python3 -c "import shutil,sys;shutil.rmtree(sys.argv[1],ignore_errors=True)" "$WORK"' EXIT
SK="$WORK/skel"; INS="$WORK/inst"
FIX=".q-system/tests/fixtures/x"

# --- skeleton: same minimal provisioning as test-kipi-update-system-state-commit.sh
mkdir -p "$SK/q-system/.q-system/scripts" "$SK/q-system/.q-system/state" \
         "$SK/q-system/hooks" "$SK/q-system/$FIX"
for f in kipi-update.sh kipi-update-preserve-scan.py kipi-update-deletion-guard.py \
         kipi-update-shipped-blobs.py validate-separation.py; do
  cp "$ROOT/$f" "$SK/$f"
done
for f in propagation-leak-gate.py fleet-replica-divergence.py containment-targets.py; do
  cp "$ROOT/q-system/.q-system/scripts/$f" "$SK/q-system/.q-system/scripts/$f"
done
cp "$ROOT/q-system/hooks/auto-commit.py" "$SK/q-system/hooks/auto-commit.py"
cat > "$SK/q-system/.q-system/state/propagation-leak-baseline.json" <<'JSON'
{"schema_version":1,"blocking_classes":["case_proof_gap","client_identity","dated_interaction","pricing","relationship","source_identity","sourced_interaction"],"classifier_sha256":null,"entries":[]}
JSON
printf 'generic skeleton content\n' > "$SK/q-system/tracked.md"
printf '{"run_type":"baseline"}\n' > "$SK/q-system/$FIX/a.jsonl"
# A tracked name that is also a glob. Without --literal-pathspecs the forced add
# reads it as a pattern and stages the instance-only local.jsonl below (PR #978
# review, minor 1: dropping the flag left this test green before this file).
printf '{"literal":true}\n' > "$SK/q-system/$FIX/*.jsonl"
( cd "$SK" && G init -q -b main && G add -A -f && G commit -qm skel )
printf '{"instances":[{"name":"testinst","path":"%s","subtree_prefix":"q-system","type":"subtree"}]}\n' \
  "$INS" > "$SK/instance-registry.json"

# --- instance: ignores *.jsonl, as every live instance does
mkdir -p "$INS/q-system/$FIX"
printf '*.jsonl\n' > "$INS/.gitignore"
printf 'instance state\n' > "$INS/q-system/tracked.md"
( cd "$INS" && G init -q -b main && G add -A && G commit -qm inst )
# Instance-only, ignored, under q-system/: must survive and stay unstaged.
printf '{"local":true}\n' > "$INS/q-system/$FIX/local.jsonl"

# --- premise: git itself refuses the plain add (pins the bug's mechanism)
cp "$SK/q-system/$FIX/a.jsonl" "$WORK/a.copy"
mkdir -p "$WORK/premise" && ( cd "$WORK/premise" && G init -q && printf '*.jsonl\n' > .gitignore &&
  cp "$WORK/a.copy" a.jsonl && G add -- a.jsonl ) >/dev/null 2>"$WORK/premise.err"
if grep -q "paths are ignored" "$WORK/premise.err"; then
  ok "premise: plain git add of an ignored path fails with 'paths are ignored'"
else
  bad "premise moved: plain git add of an ignored path did not fail ($(cat "$WORK/premise.err"))"
fi

OUT="$(bash "$SK/kipi-update.sh" 2>&1)" || true

if echo "$OUT" | grep -q "could not stage q-system sync"; then
  bad "the updater abandoned the instance: could not stage q-system sync"
else
  ok "no 'could not stage q-system sync' line"
fi

if [ -n "$(G -C "$INS" ls-tree --name-only HEAD -- "q-system/$FIX/a.jsonl")" ]; then
  ok "skeleton-tracked ignored fixture is committed in the instance"
else
  bad "skeleton-tracked fixture q-system/$FIX/a.jsonl is NOT in instance HEAD"
fi

if [ -f "$INS/q-system/$FIX/local.jsonl" ] &&
   [ -z "$(G -C "$INS" ls-files -- "q-system/$FIX/local.jsonl")" ]; then
  ok "instance-only ignored file survives and is not staged or committed"
else
  bad "instance-only ignored file was lost or force-staged into the instance"
fi

if [ "$FAIL" -ne 0 ]; then
  echo "--- updater output (testinst) ---" >&2
  echo "$OUT" | grep -A15 -- 'testinst' >&2 || echo "$OUT" | tail -30 >&2
fi
echo
echo "passed=$PASS failed=$FAIL"
[ "$FAIL" -eq 0 ] || exit 1
