#!/bin/sh
# SessionStart: put the fleet's git wrapper first on PATH for this session's Bash commands (ASK-7562).
# The wrapper gives `git grep` byte patterns, so it takes 20 MB and not gigabytes. It reaches Claude
# sessions only: the founder's terminal and his shell profile are not touched. The wrapper itself is
# q-system/.q-system/scripts/git-low-memory.sh, put in this folder by deployed_copies.py.
# The line asks at each command, so a wrapper that is missing or taken away leaves the plain git, and
# a hook that runs again at a resume adds nothing.
d="${KIPI_SHIMS_DIR:-$HOME/.local/state/kipi/shims}"
case $d in *[!A-Za-z0-9/._-]*) exit 0 ;; esac
[ -n "${CLAUDE_ENV_FILE:-}" ] || exit 0
line="[ ! -x $d/git ] || case \":\$PATH:\" in *:$d:*) ;; *) export PATH=\"$d:\$PATH\" ;; esac"
grep -qxF -- "$line" "$CLAUDE_ENV_FILE" 2>/dev/null || printf '%s\n' "$line" >> "$CLAUDE_ENV_FILE"
exit 0
