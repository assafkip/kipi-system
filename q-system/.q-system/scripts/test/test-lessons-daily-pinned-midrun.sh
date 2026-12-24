#!/usr/bin/env bash
# A commit that lands on main while the daily sync runs changes nothing in what the projects
# get and stops nothing (ASK-7405). What runs, and why: pinned_sync_fixture.sh.
#   before  RED   the commit lands between the job's last fetch and the updater's proof
#   after         the commit lands right after that proof
. "$(dirname "${BASH_SOURCE[0]}")/pinned_sync_fixture.sh"

# The case's git: lands one commit on main at the updater's own fetch ($1: before|after it).
plant() {
  local real; real="$(command -v git)"
  cat > "$C/bin/git" <<SH
#!/bin/bash
hit=; case "\$*" in *"fetch "*"main --quiet") [ -e "$C/landed" ] || hit=1 ;; esac
land() { : > "$C/landed"; ( cd "$C/pusher" && echo late > q-system/marker.md && echo late > q-system/late.md \\
  && "$real" add -A && "$real" commit -qm late && "$real" push -q origin HEAD:main ); }
[ -n "\$hit" ] && [ "$1" = before ] && land
"$real" "\$@"; rc=\$?
[ -n "\$hit" ] && [ "$1" = after ] && land
exit \$rc
SH
  chmod +x "$C/bin/git"
}
midrun() {
  new_case; move_main 2; plant "$1"; run_job
  [ -e "$C/landed" ] && ok "$1: a commit landed during the run" || bad "$1: nothing landed, so nothing was tested"
  expect_synced "$1 the proof"
  [ -e "$C/inst/q-system/late.md" ] && bad "$1: the late file reached the instance" || ok "$1: the late file did not reach the instance"
}
case_before() { midrun before; }
case_after()  { midrun after; }

run_cases "$@"
