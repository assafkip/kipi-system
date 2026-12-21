#!/usr/bin/env bash
# ASK-7748: every runner commit carries the Sana Linear identity, the converge receipt
# commit included. Pairs with the `linear-identity-env.sh` source line at the top of `kipi`.
#
# THE SCAR. ASK-7533 sourced the helper in linear-worker.sh only. kipi-dispatch.sh launches
# `./kipi converge --issue N` directly, and converge.sh authors the receipt commit itself
# (receipt_commit), never under linear-worker.sh. So under launchd's bare env that commit
# ran with KIPI_LINEAR_API_KEY empty and consulting's lefthook `linear-identity` refused it:
# converge[ASK-7494] at 2026-12-21T03:57:14Z, 29 to 43 refusals per hour after #1312 merged.
#
# WHAT RUNS. A temp KIPI_HOME holding byte copies of the shipped `kipi` and
# linear-identity-env.sh, plus a converge.sh stand-in that calls receipt_commit cut from the
# REAL converge.sh. The target repo's pre-commit hook plays the lefthook check: it records
# the key it sees and exits 2 when it is empty. Everything runs under `env -i`, the way
# launchd starts the dispatcher. Fake HOME, fake token; the real token is never read.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$(cd "$HERE/.." && pwd)"
ROOT="$(cd "$SCRIPTS/../../.." && pwd)"
pass=0; fail=0
ok(){ echo "  ok   $1"; pass=$((pass+1)); }
no(){ echo "  FAIL $1"; fail=$((fail+1)); }

W="$(mktemp -d)" || { echo "FATAL: mktemp failed" >&2; exit 1; }
case "$W" in /tmp/*|/private/tmp/*|/var/folders/*|/private/var/folders/*) : ;;
  *) echo "FATAL: unexpected temp path '$W'" >&2; exit 1 ;; esac
W="$(cd "$W" && pwd -P)"
trap 'python3 -c "import shutil,sys; shutil.rmtree(sys.argv[1], ignore_errors=True)" "$W"' EXIT

FH="$W/home"; mkdir -p "$FH/.config/kipi"
printf 'fake-sana-token\n' >"$FH/.config/kipi/linear-sana-token"

# --- the KIPI_HOME the dispatcher would run `./kipi converge` from ---------------------
mkkh(){ # $1 = dir, $2 = kipi file to install
  mkdir -p "$1/q-system/.q-system/scripts"
  cp "$2" "$1/kipi"
  cp "$SCRIPTS/linear-identity-env.sh" "$1/q-system/.q-system/scripts/"
  sed -n '/^receipt_commit() {/,/^}$/p' "$SCRIPTS/converge.sh" >"$1/q-system/.q-system/scripts/receipt_commit.sh"
  cat >"$1/q-system/.q-system/scripts/converge.sh" <<'SH'
#!/bin/bash
# Stand-in for converge.sh: only the receipt transaction's commit, using the real function.
D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG="$TREE/../converge.log"; say(){ echo "$*" >>"$LOG"; }
RECEIPT_IDENT_NAME=kipi-converge; RECEIPT_IDENT_EMAIL=converge@kipi.invalid
. "$D/receipt_commit.sh"
echo '{"issue_id":"ASK-1"}' >>"$TREE/.prd-os/receipts.jsonl"
git -C "$TREE" add .prd-os/receipts.jsonl
receipt_commit "$TREE" "prd-os receipt: ASK-1"
SH
}
mkkh "$W/kh" "$ROOT/kipi"
grep -q 'commit -q -m' "$W/kh/q-system/.q-system/scripts/receipt_commit.sh" \
  || { echo "FATAL: could not cut receipt_commit from converge.sh" >&2; exit 1; }

# --- the target worktree, with the identity check as its pre-commit hook --------------
mktree(){ # $1 = dir
  git init -q -b main "$1"
  git -C "$1" config user.email t@e.com; git -C "$1" config user.name t
  mkdir -p "$1/.prd-os"; : >"$1/.prd-os/receipts.jsonl"
  git -C "$1" add .prd-os/receipts.jsonl; git -C "$1" commit -qm init
  cat >"$1/.git/hooks/pre-commit" <<'H'
#!/bin/sh
printf '[%s]' "${KIPI_LINEAR_API_KEY:-}" >"$(git rev-parse --git-dir)/seen-key"
[ -n "${KIPI_LINEAR_API_KEY:-}" ] || { echo "linear-identity: resolved identity: founder" >&2; exit 2; }
H
  chmod +x "$1/.git/hooks/pre-commit"
}
run(){ # $1 = KIPI_HOME, $2 = tree, rest = extra env. Bare env, like launchd.
  local kh="$1" t="$2"; shift 2
  env -i HOME="$FH" PATH="/usr/bin:/bin:/usr/sbin:/sbin:$(dirname "$(command -v git)")" TREE="$t" "$@" \
    bash "$kh/kipi" converge --issue ASK-1 >/dev/null 2>&1
}
commits(){ git -C "$1" rev-list --count HEAD; }

echo "== kipi converge under a bare env: the receipt commit lands as Sana =="
mktree "$W/t1"; run "$W/kh" "$W/t1"
[ "$(cat "$W/t1/.git/seen-key" 2>/dev/null)" = "[fake-sana-token]" ] \
  && ok "the pre-commit check saw the Sana key, with KIPI_LINEAR_API_KEY unset at launch" \
  || no "the check saw '$(cat "$W/t1/.git/seen-key" 2>/dev/null)', not the Sana key"
[ "$(commits "$W/t1")" = 2 ] && ok "the receipt commit landed" || no "the receipt commit was refused"

echo "== NEGATIVE: kipi without the source line is the shipped defect =="
grep -v 'linear-identity-env.sh' "$ROOT/kipi" >"$W/kipi-old"
cmp -s "$ROOT/kipi" "$W/kipi-old" && no "the mutant changed nothing, so this negative proves nothing"
mkkh "$W/kh-old" "$W/kipi-old"
mktree "$W/t2"; run "$W/kh-old" "$W/t2"
[ "$(cat "$W/t2/.git/seen-key" 2>/dev/null)" = "[]" ] && [ "$(commits "$W/t2")" = 1 ] \
  && ok "without the source line the check sees an empty key and refuses the commit" \
  || no "the old kipi also passed, so the fix changed nothing"

echo "== the founder opt-out and a preset key are left alone =="
mktree "$W/t3"; run "$W/kh" "$W/t3" KIPI_LINEAR_IDENTITY=founder
[ "$(cat "$W/t3/.git/seen-key" 2>/dev/null)" = "[]" ] && ok "KIPI_LINEAR_IDENTITY=founder keeps the key unset" || no "founder opt-out overridden"
mktree "$W/t4"; run "$W/kh" "$W/t4" KIPI_LINEAR_API_KEY=preset
[ "$(cat "$W/t4/.git/seen-key" 2>/dev/null)" = "[preset]" ] && ok "a preset key is kept" || no "preset key overwritten"

echo "== no token file: kipi still runs under set -euo pipefail =="
mv "$FH/.config/kipi/linear-sana-token" "$W/tok.bak"
out="$(env -i HOME="$FH" PATH="/usr/bin:/bin" bash "$W/kh/kipi" help 2>&1)"; rc=$?
[ "$rc" = 0 ] && ok "missing token file is a quiet no-op (kipi help rc=0)" || no "kipi died without a token file (rc=$rc): $out"

echo "$pass passed, $fail failed"; [ "$fail" = 0 ]
