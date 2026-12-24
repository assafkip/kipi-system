#!/usr/bin/env bash
# The risk gate can read the file list of a PR over 300 files (ASK-3962).
#
# Scar, 2026-12-23: three skeleton-sync PRs (319, 327 and 1,009 files) said "risk hold
# (ERROR: no changed paths...)" on every run. GitHub answers `gh pr diff` over 300 files
# with HTTP 406 too_large, so _risk_paths() wrote an empty list, and asking the gate again
# could never change the answer.
#
# WHAT IS PINNED, through the real review-risk-lib.sh with a stub gh:
#   A. the diff answers: its list is used and the files endpoint is not asked
#   B. the diff is refused: the files endpoint's list is used, asked for the PR's own repo
#   C. the files endpoint fails part way: no list at all (the gate then holds as HIGH)
#   D. a list of 3,000, where GitHub stops: no list, since the HIGH file may be past the cut
#   E. no repo argument: gh fills in the repo of the checkout
# No network: gh is a stub on PATH.
set -uo pipefail
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LIB="${KIPI_RISK_LIB_UNDER_TEST:-$SRC_DIR/review-risk-lib.sh}"
PASS=0; FAIL=0
eq() { if [ "$2" = "$3" ]; then PASS=$((PASS + 1)); echo "  ok: $1"; else FAIL=$((FAIL + 1)); echo "  FAIL: $1: got [$2], want [$3]"; fi; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin"
cat > "$WORK/bin/gh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$WORK/calls"
case "\$1 \$2" in
  "pr diff") cat "$WORK/diff" 2>/dev/null || { echo "HTTP 406: too_large" >&2; exit 1; } ;;
  "api --paginate") cat "$WORK/files"; exit "\$(cat "$WORK/files.rc")" ;;
  *) exit 9 ;;
esac
EOF
chmod +x "$WORK/bin/gh"

paths() {  # paths <repo args> -> the list _risk_paths prints, on one line
  : > "$WORK/calls"
  PATH="$WORK/bin:$PATH" KIPI_GH_REPO_ARGS="$1" PR=77 bash -c '. "$1"; _risk_paths' _ "$LIB" 2>/dev/null | tr '\n' ' '
}

echo 0 > "$WORK/files.rc"
printf 'a.py\nb.py\n' > "$WORK/diff"; printf 'wrong.py\n' > "$WORK/files"
eq "A: the diff's own list is used" "$(paths "-R o/r")" "a.py b.py "
eq "A: ... and nothing else is asked" "$(grep -c '^api' "$WORK/calls")" "0"

rm -f "$WORK/diff"; printf 'big-1.py\nq-system/x.plist\n' > "$WORK/files"
eq "B: the diff is refused, so the files endpoint answers" "$(paths "-R o/r")" "big-1.py q-system/x.plist "
eq "B: ... for this PR in its own repo" "$(grep -c 'repos/o/r/pulls/77/files' "$WORK/calls")" "1"

echo 1 > "$WORK/files.rc"
eq "C: a read that failed part way gives no list" "$(paths "-R o/r")" ""

echo 0 > "$WORK/files.rc"; seq 1 3000 > "$WORK/files"
eq "D: a list as long as GitHub's limit gives no list" "$(paths "-R o/r")" ""
seq 1 2999 > "$WORK/files"
eq "D: ... one shorter is whole (so the check can fail)" "$(paths "-R o/r" | wc -w | tr -d ' ')" "2999"

printf 'c.py\n' > "$WORK/files"
eq "E: no repo argument" "$(paths "")" "c.py "
eq "E: ... asks the checkout's repo" "$(grep -c 'repos/{owner}/{repo}/pulls/77/files' "$WORK/calls")" "1"

echo; echo "$PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
