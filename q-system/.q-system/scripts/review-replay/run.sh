#!/usr/bin/env bash
# ASK-6627 job 1: replay old and new reviewer prompts on frozen commits.
# Usage: run.sh <pass-number>. Rounds of one PR run in series (they share the PR's
# review tree); PRs run 4 at a time. Writes only under out/pass<N>/.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PASS_N="${1:?pass number}"
OUT="$HERE/out/pass$PASS_N"; mkdir -p "$OUT"
OLD=/Users/assafkipnis/projects/kipi-wt-ask6627-replay-old
NEW=/Users/assafkipnis/projects/kipi-wt-ask6627-reviewer-prompt
export KIPI_FLEET_API_KEYS=0

one_pr() {
  local pr="$1" rc r head base before arm dir out args
  while IFS=$'\t' read -r p r head base before; do
    [ "$p" = "$pr" ] || continue
    for arm in old new; do
      dir="$OLD"; [ "$arm" = new ] && dir="$NEW"
      out="$OUT/pr$pr-r$r-$arm.md"
      [ -s "$out.json" ] && continue
      args=(--replay "$head" --replay-round "$r" --replay-out "$out")
      [ "$base" != - ] && args+=(--base "$base")
      [ "$before" != - ] && args+=(--replay-before "$before")
      echo "$(date -u +%FT%TZ) start pr$pr r$r $arm" >> "$OUT/progress.log"
      ( cd "$dir" && bash q-system/.q-system/scripts/pr-review-agent.sh "$pr" "${args[@]}" ) > "$out.log" 2>&1 </dev/null
      rc=$?
      echo "$(date -u +%FT%TZ) end   pr$pr r$r $arm rc=$rc" >> "$OUT/progress.log"
    done
  done < "$HERE/set.tsv"
}
export -f one_pr; export OUT OLD NEW HERE
cut -f1 "$HERE/set.tsv" | sort -u | xargs -P 4 -I{} bash -c 'one_pr {}'
echo "$(date -u +%FT%TZ) ALL DONE" >> "$OUT/progress.log"
