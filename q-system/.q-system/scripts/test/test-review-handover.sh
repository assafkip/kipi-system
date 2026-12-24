#!/usr/bin/env bash
# An old lane copy of the reviewer hands over to the deployed one, and says so (ASK-7444).
# Real pr-review-agent.sh in a throwaway repo with two worktrees; the deployed copy is a stub that
# names itself, so nothing reads GitHub and nothing under the real home is touched.
set -uo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
W="$(mktemp -d)"; W="$(cd "$W" && pwd -P)"; trap 'rm -rf -- "$W"' EXIT
export HOME="$W/home" GIT_CONFIG_GLOBAL=/dev/null GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
unset KIPI_REVIEW_HANDED_OVER KIPI_REVIEW_DEPLOYED KIPI_TARGET_REPO
D=q-system/.q-system/scripts; DEP="$HOME/.local/state/kipi/dispatch/kipi-system"
N=0; BAD=0
check() { if [ "$2" = "$3" ]; then N=$((N + 1)); echo "  ok: $1"; else BAD=$((BAD + 1)); echo "  FAIL: $1 (got $2, want $3)"; sed 's/^/      /' "$W/out" | head -5; fi; }

mkdir -p "$W/main/$D" "$HOME/.local/state/kipi/dispatch"
cp "$SRC/pr-review-agent.sh" "$SRC"/*-lib.sh "$SRC/fleet-run.sh" "$SRC/model_route.py" "$W/main/$D/"
git -C "$W/main" init -q -b main; git -C "$W/main" add -A; git -C "$W/main" commit -qm old
git -C "$W/main" worktree add -q -b lane "$W/lane"
git -C "$W/main" worktree add -q -b changed "$W/changed"
printf '#!/usr/bin/env bash\necho "DEPLOYED ran: $*"\n' > "$W/main/$D/pr-review-agent.sh"
git -C "$W/main" commit -qam new
git -C "$W/main" worktree add -q --detach "$DEP" main

# No arguments: a copy that keeps going stops at its own usage line, before any read.
run() { bash "$1/$D/pr-review-agent.sh" "${@:2}" >"$W/out" 2>&1; grep -c 'DEPLOYED ran' "$W/out"; }

check "an old lane copy runs the deployed reviewer" "$(run "$W/lane" 7 --post)" 1
check "it says which copy runs" "$(grep -c "older than the deployed reviewer.*$DEP/$D/pr-review-agent.sh" "$W/out")" 1
check "the arguments go along" "$(grep -c 'DEPLOYED ran: 7 --post' "$W/out")" 1

echo '# a change in this lane' >> "$W/changed/$D/review-risk-lib.sh"
check "a lane that changes the reviewer, not committed yet, keeps its own" "$(run "$W/changed")" 0
git -C "$W/changed" commit -qam change
check "a lane that changes the reviewer keeps its own" "$(run "$W/changed")" 0

git -C "$W/main" worktree add -q --detach "$W/level" main~1
git -C "$DEP" checkout -q --detach main~1
check "a copy that is not behind keeps its own" "$(run "$W/level")" 0
git -C "$DEP" checkout -q --detach main

git clone -q "$W/main" "$W/other"; git -C "$W/other" checkout -q --detach main~1
check "a checkout of another git store keeps its own" "$(run "$W/other")" 0
check "a run that was handed over is not handed over again" \
  "$(KIPI_REVIEW_HANDED_OVER=1 run "$W/lane")" 0

echo "$N passed, $BAD failed"; [ "$BAD" -eq 0 ]
