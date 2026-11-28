#!/bin/bash
# Deploys the versioned janitor to the path the launchd plists run
# (~/.config/kipi/disk_janitor.py). Until ASK-4234 the live file had no copy in
# any repo, so a rule could only be edited in place, untested. This keeps the
# previous file as .prev and refuses a copy that does not byte-match or does not
# list its rules under the system python3 the plists use.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/disk_janitor.py"
DST="${KIPI_JANITOR_DST:-$HOME/.config/kipi/disk_janitor.py}"
# ASK-5451: disk_janitor.py imports disk_report for the purgeable-pool clause in
# its floor alerts. Python resolves that import from the DEPLOYED file's own
# directory, so the module ships beside it. The import is soft, so a box missing
# it still alerts (just without the clause) rather than failing the 04:30 job.
REPORT_SRC="$HERE/disk_report.py"
REPORT_DST="$(dirname "$DST")/disk_report.py"
/usr/bin/python3 "$SRC" --list >/dev/null || { echo "install-disk-janitor: --list failed under /usr/bin/python3" >&2; exit 1; }
/usr/bin/python3 -c "import sys; sys.path.insert(0, '$HERE'); import disk_report; disk_report.volume_space()" \
  || { echo "install-disk-janitor: disk_report.py does not import under /usr/bin/python3" >&2; exit 1; }
[ -f "$DST" ] && cp "$DST" "$DST.prev"
cp "$SRC" "$DST.new" && mv "$DST.new" "$DST"
cmp -s "$SRC" "$DST" || { echo "install-disk-janitor: deployed copy differs" >&2; exit 1; }
cp "$REPORT_SRC" "$REPORT_DST.new" && mv "$REPORT_DST.new" "$REPORT_DST"
cmp -s "$REPORT_SRC" "$REPORT_DST" || { echo "install-disk-janitor: deployed disk_report.py differs" >&2; exit 1; }
echo "install-disk-janitor: $DST == $SRC ($(shasum "$DST" | cut -c1-12))"
echo "install-disk-janitor: $REPORT_DST == $REPORT_SRC ($(shasum "$REPORT_DST" | cut -c1-12))"
