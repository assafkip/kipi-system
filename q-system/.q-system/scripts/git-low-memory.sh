#!/bin/sh
# git for the fleet, first on PATH from ~/.local/state/kipi/shims: `git grep` runs with byte patterns,
# everything else is untouched. Never in ~/.local/bin: the founder's own terminal keeps the plain git.
#
# WHY (ASK-7562, 2026-12-24). `git grep -E 'a|b|c'` reads pictures and PDFs as text, and macOS's
# pattern library in a UTF-8 locale then takes memory for every word times every byte of a line. One
# search over a repo with 51 pictures: 920 MB. With 15 words over the whole repo: 5 to 12 GB for six
# seconds, and macOS wrote that memory to disk as swap files, so free disk fell under the fleet's stop.
# With LC_CTYPE=C the same search takes 20 MB. No git setting reaches it: grep.patternType does not
# apply to a command that says -E, and grep.threads changes nothing.
#
# A pattern with letters outside ASCII keeps its locale: [é] is one letter there and two bytes here.
# Installed and kept equal to origin/main by deployed_copies.py (deployed-copies.json, git_low_memory).
set -f
grep=0
for a in "$@"; do
  case $a in grep) grep=1 ;; esac
done
if [ $grep = 1 ]; then
  all=${LC_ALL-} ascii=1
  LC_ALL=C      # a UTF-8 shell sorts plain letters outside the range from space to ~
  for a in "$@"; do
    case $a in *[!\ -~]*) ascii=0 ;; esac
  done
  if [ $ascii = 1 ]; then
    LC_CTYPE=C; export LC_CTYPE
    [ -n "$all" ] || unset LC_ALL
  elif [ -n "$all" ]; then
    LC_ALL=$all
  else
    unset LC_ALL
  fi
fi

# The next git on PATH. exec keeps the process id, so a second pass with the same id means that a copy
# of this file was found: go to the system's git instead of calling each other for good.
if [ "${KIPI_GIT_PASS:-}" != "$$" ]; then
  KIPI_GIT_PASS=$$; export KIPI_GIT_PASS
  old=${IFS-}; IFS=:
  for d in $PATH; do
    [ -n "$d" ] && [ -f "$d/git" ] && [ -x "$d/git" ] || continue
    [ "$d/git" -ef "$0" ] && continue
    IFS=$old
    exec "$d/git" "$@"
  done
fi
exec /usr/bin/git "$@"
