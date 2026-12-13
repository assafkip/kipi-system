#!/usr/bin/env bash
# ASK-6627 job 1: replay old and new reviewer prompts on frozen commits.
# Usage: run.sh <pass-number>. Rounds of one PR run in series (they share the PR's
# review tree); PRs run 4 at a time. Writes only under $REPLAY_DIR/out/pass<N>/.
#
# Each round runs SAMPLES times per arm (default 3) and keeps every output as
# pr<P>-r<R>-<arm>-s<K>.md[.json]. Why: with one sample per round, pass 3 could not
# tell a prompt edit from sampling noise (C6 missed by both arms in all 3 passes,
# #1063 R1 flipped verdict with no edit aimed at it). score.py votes on the samples.
# RCA: q-system/output/rca/rca-ask6627-prs-never-converge-2026-12-09.md, addendum 2026-12-10.
#
# REPLAY_DIR holds set.tsv and out/. It defaults to the main checkout's untracked
# replay dir, because a worktree's q-system/output/ is empty (gitignored).
set -uo pipefail
PASS_N="${1:?pass number}"
REPLAY_DIR="${REPLAY_DIR:-$HOME/projects/kipi-system/q-system/output/replay-ask6627}"
SAMPLES="${SAMPLES:-3}"
OUT="$REPLAY_DIR/out/pass$PASS_N"; mkdir -p "$OUT"
OLD="${OLD:-$HOME/projects/kipi-wt-ask6627-replay-old}"
NEW="${NEW:-$HOME/projects/kipi-wt-ask6627-reviewer-prompt}"
export KIPI_FLEET_API_KEYS=0

# The --replay flags live only on the ASK-6627 arm branches, never on main. Check
# both arm trees before a pass, so a wrong tree fails here and not 96 runs later.
for tree in "$OLD" "$NEW"; do
  if ! grep -q -- '--replay-out' "$tree/q-system/.q-system/scripts/pr-review-agent.sh" 2>/dev/null; then
    echo "run.sh: $tree has no pr-review-agent.sh with --replay-out; set OLD/NEW to the replay arm trees" >&2
    exit 2
  fi
done

one_pr() {
  local pr="$1" p rc r head base before arm dir out args k
  while IFS=$'\t' read -r p r head base before; do
    [ "$p" = "$pr" ] || continue
    for k in $(seq 1 "$SAMPLES"); do
      for arm in old new; do
        dir="$OLD"; [ "$arm" = new ] && dir="$NEW"
        out="$OUT/pr$pr-r$r-$arm-s$k.md"
        # Resume skips only a record that parses: a truncated one is re-run, not kept forever.
        python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$out.json" 2>/dev/null && continue
        args=(--replay "$head" --replay-round "$r" --replay-out "$out")
        [ "$base" != - ] && args+=(--base "$base")
        [ "$before" != - ] && args+=(--replay-before "$before")
        echo "$(date -u +%FT%TZ) start pr$pr r$r $arm s$k" >> "$OUT/progress.log"
        ( cd "$dir" && bash q-system/.q-system/scripts/pr-review-agent.sh "$pr" "${args[@]}" ) > "$out.log" 2>&1 </dev/null
        rc=$?
        echo "$(date -u +%FT%TZ) end   pr$pr r$r $arm s$k rc=$rc" >> "$OUT/progress.log"
      done
    done
  done < "$REPLAY_DIR/set.tsv"
}
export -f one_pr; export OUT OLD NEW REPLAY_DIR SAMPLES
cut -f1 "$REPLAY_DIR/set.tsv" | sort -u | xargs -P 4 -I{} bash -c 'one_pr {}'
# Completeness is checked per record the set names, never as a pass-wide total: a
# total let stale extra records mask a whole missing round (PR #1080 review round 2).
missing=$(python3 - "$OUT" "$REPLAY_DIR/set.tsv" "$SAMPLES" <<'PY'
import json, sys
out, set_tsv, samples = sys.argv[1], sys.argv[2], int(sys.argv[3])
for line in open(set_tsv):
    if not line.strip():
        continue
    pr, r = line.split("\t")[:2]
    for arm in ("old", "new"):
        for k in range(1, samples + 1):
            p = f"{out}/pr{pr}-r{r}-{arm}-s{k}.md.json"
            try:
                json.load(open(p))
            except (OSError, ValueError):
                print(f"pr{pr}-r{r}-{arm}-s{k}")
PY
)
# A pass with any missing record is not done: exit 1 so the caller re-runs it (resume skips the good ones).
if [ -n "$missing" ]; then
  echo "$(date -u +%FT%TZ) INCOMPLETE: $(echo "$missing" | wc -l | tr -d ' ') records missing" >> "$OUT/progress.log"
  echo "run.sh: missing sample records, re-run to resume: $(echo $missing)" >&2
  exit 1
fi
echo "$(date -u +%FT%TZ) ALL DONE" >> "$OUT/progress.log"
