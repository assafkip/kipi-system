#!/usr/bin/env bash
# cloud-setup.sh: put the tools a Claude Code cloud session needs for this repo in place (ASK-8015).
#
#   bash q-system/.q-system/scripts/cloud-setup.sh
#
# A cloud session starts from a clean Linux image. The commit checks in lefthook.yml and the
# tests need tools that image does not have. One line per tool on stdout: its name and version,
# or MISSING. Exit 0 when every tool answers, 1 when one does not.
#
# Safe to run twice: a tool that already answers with the right version is left alone, so a
# second run installs nothing and needs no network. Needs no secret and asks for none.
#
# Not here: the MCP server's own tests (kipi-mcp[dev] and uv). Those run on GitHub.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
BIN="${CLOUD_SETUP_BIN:-/usr/local/bin}"

# One home for the lefthook pin: the line GitHub's own checks install from.
LEFTHOOK_PIN="$(sed -nE 's/.*lefthook==([0-9][0-9.]*).*/\1/p' "$ROOT/.github/workflows/validate.yml" | head -1)"
[ -n "$LEFTHOOK_PIN" ] || { echo "cloud-setup: no lefthook==<version> in .github/workflows/validate.yml" >&2; exit 1; }
# No file in this repo named a gitleaks version on 2026-12-24, so this line is the pin.
GITLEAKS_PIN="8.30.1"

pip_install() { python3 -m pip install --quiet --disable-pip-version-check --root-user-action=ignore "$@" >&2; }

# Each version_<tool> prints the version of a tool that RUNS, and nothing when it does not.
version_pytest() { python3 -m pytest --version 2>/dev/null | awk '{print $2}'; }
# An import, not a package list: a package that is listed and does not load is not a tool.
version_xdist() { python3 -c 'import xdist; print(xdist.__version__)' 2>/dev/null; }
version_pyyaml() { python3 -c 'import yaml; print(yaml.__version__)' 2>/dev/null; }
version_filter_repo() {
  # Its own --version prints a hash, so the number comes from the installed package.
  git-filter-repo --version >/dev/null 2>&1 || return 0
  python3 -c 'from importlib.metadata import version; print(version("git-filter-repo"))' 2>/dev/null
}
version_lefthook() { lefthook version 2>/dev/null | awk '{print $1}'; }
version_gitleaks() { gitleaks version 2>/dev/null | sed 's/^v//'; }
version_chromium() {
  # Starts the browser, as validate.yml does: an installed package with no browser is not a tool.
  python3 -c 'import PIL
from playwright.sync_api import sync_playwright as p
w = p().start(); print(w.chromium.launch().version); w.stop()' 2>/dev/null
}

install_pytest() { pip_install pytest; }
install_xdist() { pip_install pytest-xdist; }
install_pyyaml() { pip_install pyyaml; }
install_filter_repo() { pip_install git-filter-repo; }
install_lefthook() { pip_install "lefthook==$LEFTHOOK_PIN"; }
install_gitleaks() {
  # The Go module proxy, checked against Go's checksum database. The release page on GitHub
  # answered 403 in a cloud session (2026-12-24). A plain `go install` build does not know its
  # own version, hence -X.
  GOBIN="$BIN" go install \
    -ldflags "-X github.com/zricethezav/gitleaks/v8/version.Version=$GITLEAKS_PIN" \
    "github.com/zricethezav/gitleaks/v8@v$GITLEAKS_PIN" >&2
}
install_chromium() {
  # The cloud image ships a Chromium and the Node Playwright that matches it. The Python package
  # of that same version finds that browser, so nothing is downloaded. Without them, the newest.
  local have
  have="$(playwright --version 2>/dev/null | awk '{print $2}')"
  pip_install "playwright${have:+==$have}" pillow || return 1
  [ -n "$(version_chromium)" ] || python3 -m playwright install chromium >&2
}

missing=0
ensure() { # ensure <name> <function suffix> [version it must be]
  local name="$1" fn="$2" want="${3:-}" got
  got="$("version_$fn")"
  if [ -z "$got" ] || { [ -n "$want" ] && [ "$got" != "$want" ]; }; then
    "install_$fn"
    hash -r
    got="$("version_$fn")"
  fi
  if [ -z "$got" ]; then
    echo "$name MISSING"; missing=1
  elif [ -n "$want" ] && [ "$got" != "$want" ]; then
    echo "$name $got, not the pinned $want"; missing=1
  else
    echo "$name $got"
  fi
}

# The first three are the list in q-system/.q-system/requirements-verify.txt; the test compares.
ensure pytest pytest
ensure pytest-xdist xdist
ensure pyyaml pyyaml
ensure git-filter-repo filter_repo
ensure lefthook lefthook "$LEFTHOOK_PIN"
ensure gitleaks gitleaks "$GITLEAKS_PIN"
ensure playwright-chromium chromium

[ "$missing" = 0 ] || echo "cloud-setup: not ready, see the lines above" >&2
exit "$missing"
