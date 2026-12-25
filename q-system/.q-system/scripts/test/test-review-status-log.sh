#!/usr/bin/env bash
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGENT="$HERE/../pr-review-agent.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok() { PASS=$((PASS + 1)); echo "  ok: $1"; }

[ -f "$AGENT" ] || fail "missing $AGENT"
FN="$WORK/note_degraded_transition.sh"
awk '/^note_degraded_transition\(\) \{/{on=1} on{print} on && /^\}/{exit}' "$AGENT" > "$FN"
[ -s "$FN" ] || fail "could not extract note_degraded_transition from $AGENT"

cat > "$WORK/notify" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$CALLS"
EOF
chmod +x "$WORK/notify"

run_transition() {  # run_transition <context> <now> <prev> [reason]
  local ctx="$1" now="$2" prev="$3" reason="${4:-}" d="$WORK/$1-$2-$3"
  mkdir -p "$d"
  printf '%s\n' "$prev" > "$d/degraded.state"
  : > "$d/calls"
  ( set +u
    TS() { echo "2026-12-25T00:00:00Z"; }
    DEGRADED_STATE="$d/degraded.state"; NOTIFY="$WORK/notify"; CALLS="$d/calls"
    export CALLS
    PR=901; STATUS_CONTEXT="$ctx"
    . "$FN"
    note_degraded_transition "$now" "$reason"
  )
  printf '%s\n' "$d"
}

for ctx in kipi/codex-approved kipi/reviewer-approved; do
  d="$(run_transition "$ctx" 0 1 "codex produced a usable review")"
  line="reviewer: codex is BACK (PR #901) -- $ctx is an independent second opinion again."
  grep -qF "$line" "$d/degraded.log" || fail "$ctx recovery is not in the status log"
  grep -qF "cause: codex produced a usable review" "$d/degraded.log" \
    || fail "$ctx recovery log names no cause"
  [ ! -s "$d/calls" ] || fail "$ctx recovery called the alert path: $(cat "$d/calls")"
  ok "$ctx recovery writes a caused log line and calls no alert"

  before="$(wc -l < "$d/degraded.log" | tr -d ' ')"
  ( set +u
    TS() { echo "2026-12-25T00:00:01Z"; }
    DEGRADED_STATE="$d/degraded.state"; NOTIFY="$WORK/notify"; CALLS="$d/calls"
    export CALLS
    PR=901; STATUS_CONTEXT="$ctx"
    . "$FN"
    note_degraded_transition 0 "codex produced a usable review"
  )
  [ "$(wc -l < "$d/degraded.log" | tr -d ' ')" = "$before" ] \
    || fail "$ctx repeated recovery wrote a second transition line"
  [ ! -s "$d/calls" ] || fail "$ctx repeated recovery called the alert path"
  ok "$ctx unchanged state stays quiet"
done

d="$(run_transition kipi/codex-approved 1 0 "every review-chain link failed")"
grep -qF "reviewer: codex is not producing an independent review (PR #901): every review-chain link failed." \
  "$d/calls" || fail "entering degraded no longer alerts"
grep -qF "cause: every review-chain link failed" "$d/degraded.log" \
  || fail "the degraded log names no cause"
ok "entering degraded still alerts once and logs its cause"

echo "PASS: $PASS/$PASS review status log checks"