#!/usr/bin/env bash
# Reviewed per-project holds exempt only their own paths from ASK-3821 and sync.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
fail() { echo "FAIL: $1" >&2; exit 1; }
G() { git -c user.email=t@t.t -c user.name=test -c commit.gpgsign=false "$@"; }
TOP="$(command mktemp -d)"; trap 'rm -rf "$TOP"' EXIT
mktemp() { command mktemp "$@" "$TOP/case.XXXXXX"; }
export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=t@t.t GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=t@t.t
Q=q-system/.q-system/scripts/shared.py P=plugins/demo/shared.py
SQ=q-system/stale.txt SP=plugins/demo/stale.txt

build() {
  local w="$1" sk="$1/sk" in="$1/in" f old
  mkdir -p "$sk/q-system/.q-system/scripts" "$sk/q-system/.q-system/state" \
    "$sk/q-system/hooks" "$sk/plugins/demo" "$in/q-system/.q-system/scripts" \
    "$in/plugins/demo" "$in/.claude"
  sed 's/^MODEL_FREE_FLOOR_KB=.*/MODEL_FREE_FLOOR_KB=0/' "$ROOT/kipi-update.sh" >"$sk/kipi-update.sh"
  grep -q '^MODEL_FREE_FLOOR_KB=0$' "$sk/kipi-update.sh" || fail "disk floor mutant failed"
  for f in kipi-update-preserve-scan.py kipi-update-deletion-guard.py kipi-update-instance-ahead.py \
      kipi-update-shipped-blobs.py kipi-update-preservation-overrides.json validate-separation.py; do cp "$ROOT/$f" "$sk/$f"; done
  for f in propagation-leak-gate.py containment-targets.py fleet-replica-divergence.py update-preservation-manifest.py; do
    cp "$ROOT/q-system/.q-system/scripts/$f" "$sk/q-system/.q-system/scripts/$f"; done
  cp "$ROOT/q-system/hooks/auto-commit.py" "$sk/q-system/hooks/auto-commit.py"
  printf '{"schema_version":1,"blocking_classes":["case_proof_gap","client_identity","dated_interaction","pricing","relationship","source_identity","sourced_interaction"],"classifier_sha256":null,"entries":[]}\n' \
    >"$sk/q-system/.q-system/state/propagation-leak-baseline.json"
  printf 'def shipped():\n    return 1\n' >"$sk/$Q"; printf 'def shipped():\n    return 1\n' >"$sk/$P"
  printf 'old\n' >"$sk/$SQ"; printf 'old\n' >"$sk/$SP"
  (cd "$sk" && G init -q -b main && G add -A -f && G commit -qm v1)
  printf 'def shipped():\n    return 2\n' >"$sk/$Q"; printf 'def shipped():\n    return 2\n' >"$sk/$P"
  printf 'newer\n' >"$sk/$SQ"; printf 'newer\n' >"$sk/$SP"; printf 'new\n' >"$sk/q-system/new.txt"
  (cd "$sk" && G add -A -f && G commit -qm v2)
  printf '{"instances":[{"name":"ASK_AI_consultant","path":"%s","subtree_prefix":"q-system","type":"subtree"}]}\n' "$in" >"$sk/instance-registry.json"
  cp "$sk/$SQ" "$in/$SQ"; cp "$sk/$SP" "$in/$SP"; printf 'old\n' >"$in/$SQ"; printf 'old\n' >"$in/$SP"
  printf 'def shipped():\n    return 1\n' >"$in/$Q"; printf 'def shipped():\n    return 1\n' >"$in/$P"
  old=2000-01-01T00:00:00+0000
  (cd "$in" && G init -q -b main && G add -A -f && GIT_AUTHOR_DATE="$old" GIT_COMMITTER_DATE="$old" G commit -qm base)
  printf 'def shipped():\n    return 2\n\ndef project_only():\n    return 3\n' >"$in/$Q"
  printf 'def shipped():\n    return 2\n\ndef project_only():\n    return 3\n' >"$in/$P"
  chmod 750 "$in/$Q"; chmod 640 "$in/$P"; (cd "$in" && G add -A && G commit -qm 'today: project functions')
  cp "$in/$Q" "$w/q.expected"; cp "$in/$P" "$w/p.expected"
}

holds() { # skeleton, project, paths...
  local sk="$1" project="$2"; shift 2
  python3 - "$sk/kipi-update-holds.json" "$project" "$@" <<'PY'
import json,sys
p,project=sys.argv[1:3]
json.dump({"schema_version":1,"holds":[{"project":project,"path":x,"reason":"reviewed project edit","since":"2026-12-30"} for x in sys.argv[3:]]},open(p,"w"))
PY
  (cd "$sk" && G add kipi-update-holds.json && G commit -qm holds)
}
mode_of() { python3 -c 'import os,sys; print(oct(os.stat(sys.argv[1]).st_mode & 0o777)[2:])' "$1"; }   # stat differs on Linux
run() { local w="$1" mode="${2:-}"; RC=0; HOME="$w/home" bash "$w/sk/kipi-update.sh" $mode >"$w/out" 2>&1 || RC=$?; }
refused() { grep -q 'REFUSING SYNC' "$1/out" && grep -q 'Failed:  1' "$1/out" || fail "not refused: $(tail -20 "$1/out")"; }
same() { cmp -s "$1/in/$Q" "$1/q.expected" && cmp -s "$1/in/$P" "$1/p.expected" || fail "held bytes changed"; }
stale() { grep -qx old "$1/in/$SQ" && grep -qx old "$1/in/$SP" || fail "an unheld stale file changed"; }

case_a() { local w; w=$(mktemp -d); build "$w"; run "$w"; refused "$w"; same "$w"; stale "$w"; echo 'PASS a: no hold keeps the guard and all bytes'; }
case_b() {
  local w head own; w=$(mktemp -d); build "$w"; own=q-system/.q-system/scripts/test-own.sh
  printf 'own\n' >"$w/in/$own"; (cd "$w/in" && G add -A && G commit -qm 'today: a test only the project has')
  holds "$w/sk" ASK_AI_consultant "$Q" "$P" "$own"; head=$(G -C "$w/in" rev-parse HEAD); run "$w"
  grep -q 'Updated: 1' "$w/out" && grep -q 'Failed:  0' "$w/out" || fail "held run failed: $(tail -25 "$w/out")"
  same "$w"; [ "$(mode_of "$w/in/$Q")" = 750 ] && [ "$(mode_of "$w/in/$P")" = 640 ] || fail "held mode changed"
  grep -qx newer "$w/in/$SQ" && grep -qx newer "$w/in/$SP" || fail "unheld stale files did not sync: q=$(cat "$w/in/$SQ") p=$(cat "$w/in/$SP")"
  G -C "$w/in" diff --name-only "$head"..HEAD >"$w/committed"
  grep -qx "$SQ" "$w/committed" && grep -qx "$SP" "$w/committed" || fail "sync commits did not land"
  ! grep -Ex "$Q|$P" "$w/committed" || fail "a sync commit named a held path"
  grep -F "held: $Q (reviewed project edit)" "$w/out" >/dev/null && grep -F "held: $P (reviewed project edit)" "$w/out" >/dev/null && ! grep -E "instance ahead: ($Q|$P)" "$w/out" >/dev/null || fail "held lines missing, or a hold was instance-ahead"
  grep -F 'HELD: 3 file(s) kept as the project has them (kipi-update-holds.json)' "$w/out" >/dev/null || fail "HELD summary missing"
  grep -qx own "$w/in/$own" || fail "the sync deleted a held file only the project has"
  echo 'PASS b: both holds preserve bytes/modes, sync the rest, and are reported'
}
case_c() { local w; w=$(mktemp -d); build "$w"; holds "$w/sk" ASK_AI_consultant "$Q"; run "$w"; refused "$w"; grep -q "$P" "$w/out" || fail "unheld plugin not named"; same "$w"; stale "$w"; echo 'PASS c: one hold does not excuse the other file'; }
case_d() { local w head; w=$(mktemp -d); build "$w"; holds "$w/sk" ASK_AI_consultant "$Q" "$P"; head=$(G -C "$w/in" rev-parse HEAD); run "$w" --dry-run; [ "$RC" -eq 0 ] || fail "dry run refused: $(tail -20 "$w/out")"; same "$w"; stale "$w"; [ "$(G -C "$w/in" rev-parse HEAD)" = "$head" ] && [ -z "$(G -C "$w/in" status --porcelain)" ] || fail "dry run wrote"; grep -c 'held:' "$w/out" | grep -qx 2 || fail "dry run did not say held"; echo 'PASS d: dry run previews holds without writing'; }
case_e() { local w; w=$(mktemp -d); build "$w"; holds "$w/sk" investigations "$Q" "$P"; run "$w"; refused "$w"; ! grep -q 'held:' "$w/out" || fail "another project's hold applied"; same "$w"; echo 'PASS e: project names scope holds'; }
case_f() {
  local kind w head; for kind in broken dotdot; do w=$(mktemp -d); build "$w"
    if [ "$kind" = broken ]; then printf '{' >"$w/sk/kipi-update-holds.json"; (cd "$w/sk" && G add kipi-update-holds.json && G commit -qm invalid); else holds "$w/sk" ASK_AI_consultant ../escape; fi
    head=$(G -C "$w/in" rev-parse HEAD); run "$w"
    grep -q 'Failed:  1' "$w/out" && grep -q 'invalid kipi-update-holds.json' "$w/out" || fail "$kind list did not refuse as invalid: $(tail -15 "$w/out")"; same "$w"; stale "$w"
    [ "$(G -C "$w/in" rev-parse HEAD)" = "$head" ] && [ -z "$(G -C "$w/in" status --porcelain)" ] || fail "$kind list wrote"
  done; echo 'PASS f: broken JSON and .. fail closed without a write'
}
case_g() {
  local w; w=$(mktemp -d); build "$w"; holds "$w/sk" ASK_AI_consultant "$Q" "$P" "$SQ" q-system/new.txt; run "$w"
  grep -q 'Updated: 1' "$w/out" && grep -q 'Failed:  0' "$w/out" || fail "not-needed run failed: $(tail -20 "$w/out")"
  grep -F "hold not needed: $SQ" "$w/out" >/dev/null && grep -F 'hold not needed: q-system/new.txt' "$w/out" >/dev/null || fail "not-needed lines missing"
  grep -qx newer "$w/in/$SQ" && grep -qx new "$w/in/q-system/new.txt" || fail "not-needed hold was applied"
  grep -F 'HELD: 2 file(s)' "$w/out" >/dev/null || fail "not-needed holds counted"; echo 'PASS g: shipped or absent files are not held'
}
case_h() {
  local w; w=$(mktemp -d); build "$w"; holds "$w/sk" ASK_AI_consultant "$Q"; mkdir -p "$w/home/.config/kipi"
  cp "$w/sk/kipi-update-holds.json" "$w/keep"; (cd "$w/sk" && holds "$w/sk" ASK_AI_consultant "$P")
  mv "$w/sk/kipi-update-holds.json" "$w/home/.config/kipi/"; mv "$w/keep" "$w/sk/kipi-update-holds.json"
  (cd "$w/sk" && G commit -qam 'the public row'); run "$w"
  grep -q 'Updated: 1' "$w/out" && grep -F 'HELD: 2 file(s)' "$w/out" >/dev/null || fail "the local list was not read: $(tail -20 "$w/out")"; same "$w"
  printf '{' >"$w/home/.config/kipi/kipi-update-holds.json"; run "$w"
  grep -q 'invalid kipi-update-holds.json' "$w/out" || fail "a broken local list read as empty"; echo 'PASS h: the local list adds rows, and a broken one refuses'
}
case_i() {
  local w kind f k; for kind in untracked edited; do for f in "$Q" "$P"; do
    w=$(mktemp -d); build "$w"; holds "$w/sk" ASK_AI_consultant "$Q" "$P"
    if [ "$kind" = untracked ]; then (cd "$w/in" && G rm -q --cached -- "$f" && G commit -qm untracked)
    else for k in "$w/in/$f" "$w/$([ "$f" = "$Q" ] && echo q || echo p).expected"; do printf '# mine, not committed\n' >>"$k"; done; fi
    run "$w"; grep -qF "hold not applied: $f" "$w/out" && grep -q 'Failed:  1' "$w/out" || fail "$kind $f was held: $(tail -20 "$w/out")"
    same "$w"; ! G -C "$w/in" log --format=%s -- "$f" | grep -q '^chore: sync' || fail "$kind $f went into a sync commit"
  done; done
  w=$(mktemp -d); build "$w"; holds "$w/sk" ASK_AI_consultant "$Q" "$P" .claude/rules/own.md; mkdir -p "$w/in/.claude/rules"
  (cd "$w/in" && printf 'mine\n' >.claude/rules/own.md && G add -A && G commit -qm rule); run "$w"
  grep -qF 'hold not applied: .claude/rules/own.md' "$w/out" || fail "a .claude row reads as held"
  echo 'PASS i: a hold covers committed bytes under q-system/ and plugins/ only'
}
for c in ${CASE:-a b c d e f g h i}; do "case_$c"; done
