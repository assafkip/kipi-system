#!/usr/bin/env bash
# ASK-5298: the legacy pr-<N>.verdict.json read fallback belongs to the home repo.
#
# THE SCAR: 2026-11-15, ktlyst-saas-product PR #31 had no repo-keyed record, so
# verdict_record_path fell through to the legacy pr-31.verdict.json, which is
# kipi-system's PR #31 (ASK-189). The worker reported that verdict against
# ASK-4901. Only the head-sha guard stopped it counting.
#
# Both directions are pinned. The dangerous one is over-scoping: if the home repo
# loses its ~90 legacy records, every open PR reads unreviewed and reviewer-floor
# turns the fleet red at once.
#
# Sources the lib from this tree; reads and writes only a mktemp dir, never
# ~/.config/kipi/pr-reviews.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
LIB="$ROOT/q-system/.q-system/scripts/repo-slug-lib.sh"
[ -f "$LIB" ] || { echo "FAIL: no lib at $LIB"; exit 1; }
# shellcheck source=/dev/null
. "$LIB"
unset KIPI_LEGACY_VERDICT_SLUG

PASS=0; FAILS=0
ok()  { PASS=$((PASS + 1)); echo "  ok: $1"; }
bad() { FAILS=$((FAILS + 1)); echo "  FAIL: $1"; }

D="$(mktemp -d)"; trap 'rm -rf "$D"' EXIT
printf '{"verdict":"APPROVE WITH NITS","pr":31,"issue":"ASK-189"}\n' > "$D/pr-31.verdict.json"
HOME_SLUG="assafkip/kipi-system"
FOREIGN="assafkip/ktlyst-saas-product"

# Negative self-test of the fixture: the legacy file is really there.
[ -f "$D/pr-31.verdict.json" ] || { echo "FAIL: fixture missing"; exit 1; }

# 1. THE BUG: a foreign slug must not resolve to the home repo's legacy record.
got="$(verdict_record_path "$D" "$FOREIGN" 31)"
if [ "$got" = "$D/pr-31.verdict.json" ]; then
  bad "foreign slug $FOREIGN resolved to the HOME repo's legacy record ($got)"
else
  [ "$got" = "$D/assafkip_ktlyst-saas-product__pr-31.verdict.json" ] \
    && ok "foreign slug resolves to its own keyed path, not the legacy record" \
    || bad "foreign slug resolved to an unexpected path: $got"
fi
# Same, in the owner_repo spelling the original reproducer used.
got="$(verdict_record_path "$D" "assafkip_ktlyst-saas-product" 31)"
[ "$got" != "$D/pr-31.verdict.json" ] && ok "foreign slug in owner_repo form is refused the legacy record too" \
  || bad "foreign slug (owner_repo form) resolved to the legacy record"

# 2. CONTROL: the home repo still reads its legacy record (both spellings).
got="$(verdict_record_path "$D" "$HOME_SLUG" 31)"
[ "$got" = "$D/pr-31.verdict.json" ] && ok "home repo still reads its legacy record" \
  || bad "OVER-SCOPED: the home repo lost its legacy record (got $got)"
got="$(verdict_record_path "$D" "assafkip_kipi-system" 31)"
[ "$got" = "$D/pr-31.verdict.json" ] && ok "home repo in owner_repo form reads its legacy record" \
  || bad "OVER-SCOPED: home repo (owner_repo form) lost its legacy record (got $got)"

# 3. Precedence unchanged: for the home repo a keyed record beats the legacy one.
printf '{"verdict":"APPROVE","pr":31}\n' > "$D/assafkip_kipi-system__pr-31.verdict.json"
got="$(verdict_record_path "$D" "$HOME_SLUG" 31)"
[ "$got" = "$D/assafkip_kipi-system__pr-31.verdict.json" ] && ok "keyed record still beats legacy for the home repo" \
  || bad "precedence changed: home repo read $got over its keyed record"

# 4. No slug is the legacy shape itself (artifact_key's own rule), unchanged.
got="$(verdict_record_path "$D" "" 31)"
[ "$got" = "$D/pr-31.verdict.json" ] && ok "empty slug still reads the legacy shape" \
  || bad "empty slug resolved to $got"

# 5. The home slug is overridable, so another install can name its own.
got="$(KIPI_LEGACY_VERDICT_SLUG="$FOREIGN" verdict_record_path "$D" "$FOREIGN" 31)"
[ "$got" = "$D/pr-31.verdict.json" ] && ok "KIPI_LEGACY_VERDICT_SLUG moves the home repo" \
  || bad "KIPI_LEGACY_VERDICT_SLUG ignored (got $got)"

echo "PASS: $PASS  FAIL: $FAILS"
[ "$FAILS" -eq 0 ]
