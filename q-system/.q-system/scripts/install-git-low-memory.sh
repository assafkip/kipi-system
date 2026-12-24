#!/bin/bash
# Puts git-low-memory.sh at ~/.local/bin/git, ahead of the real git on PATH (ASK-7562).
# Called by deployed_copies.py --refresh. To take it off: remove ~/.local/bin/git and the
# git_low_memory row of deployed-copies.json.
#
# Every git call on the machine goes through this file, so it is tried before it is put in place:
# the new file must answer like the real git, and a git that is not ours is never written over.
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)/git-low-memory.sh"
DST="${KIPI_GIT_LOW_MEMORY_DST:-$HOME/.local/bin/git}"
if [ -e "$DST" ] && ! grep -q 'KIPI_GIT_PASS' "$DST"; then
  echo "install-git-low-memory: $DST is another git, left as it is" >&2; exit 1
fi
mkdir -p "$(dirname "$DST")"
cp "$SRC" "$DST.new" && chmod 755 "$DST.new"
want="$(PATH="/opt/homebrew/bin:/usr/bin:/bin" git --version)"
got="$(PATH="/opt/homebrew/bin:/usr/bin:/bin" "$DST.new" --version)" || got=""
[ -n "$want" ] && [ "$got" = "$want" ] || { echo "install-git-low-memory: the new file does not answer like git" >&2; exit 1; }
mv "$DST.new" "$DST"
cmp -s "$SRC" "$DST" || { echo "install-git-low-memory: deployed copy differs" >&2; exit 1; }
echo "install-git-low-memory: $DST == $SRC"
