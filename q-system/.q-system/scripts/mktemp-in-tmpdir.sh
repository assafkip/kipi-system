# mktemp-in-tmpdir.sh -- read by every bash script through BASH_ENV. It makes mktemp follow TMPDIR.
#
# WHY (ASK-7444). On macOS `mktemp -d` and `mktemp -t name` ignore TMPDIR and use the user's own
# temp folder. So a build or a review that had its own TMPDIR still left every shell test's
# folder behind. Setting PATH once does not hold: a login shell puts /usr/bin in front again.
#
# A program on PATH, not a shell function: tests link their tools with `command -v mktemp`,
# and for a function that prints no path. A test's own mktemp stays first.
case "${OSTYPE:-}" in darwin*)
  if [ "$(type -P mktemp)" = /usr/bin/mktemp ]; then
    PATH="$(cd "${BASH_SOURCE[0]%/*}" && pwd)/tmpbin:$PATH"
    export PATH
  fi
esac
