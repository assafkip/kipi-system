# mktemp-in-tmpdir.sh -- read by every bash script through BASH_ENV. It makes mktemp follow TMPDIR.
#
# WHY (ASK-7444). On macOS `mktemp -d` and `mktemp -t name` ignore TMPDIR and use the user's own
# temp folder. So a build or a review that had its own TMPDIR still left every shell test's
# folder behind. A PATH entry does not hold: a login shell puts /usr/bin in front again.
case "${OSTYPE:-}" in darwin*)
  mktemp() {
    local flags="" prefix="tmp" arg want=""
    for arg in "$@"; do
      if [ -n "$want" ]; then prefix="$arg"; want=""; continue; fi
      case "$arg" in
        -d|-q|-u|-dq|-qd|-du|-ud) flags="$flags $arg" ;;
        --directory) flags="$flags -d" ;;
        --quiet) flags="$flags -q" ;;
        -t) want=1 ;;
        -dt) flags="$flags -d"; want=1 ;;
        # Any other form names its own path. It is not ours to move.
        *) command mktemp "$@"; return ;;
      esac
    done
    if [ -n "$want" ] || [ ! -d "${TMPDIR:-}" ]; then command mktemp "$@"; return; fi
    # shellcheck disable=SC2086
    command mktemp $flags "${TMPDIR%/}/$prefix.XXXXXXXXXX"
  }
esac
