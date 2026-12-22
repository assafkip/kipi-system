#!/usr/bin/env bash
# Pairs with receipt_not_repo_content() and its call in receipt_ensure() in
# converge.sh (ASK-7806).
#
# THE SCAR, measured 2026-12-21: 42 approved, armed PRs in 7 days ended
# "DONE exit-1 ... BUT no prd-os receipt covers the head: the receipt commit was
# REFUSED". 34 were in one instance whose .gitignore holds a blanket `*.jsonl`
# (for session transcripts), so `git add -- .prd-os/receipts.jsonl` printed
# "The following paths are ignored by one of your .gitignore files" and the
# ledger line was rolled back. No workflow there reads a receipt, and the PRs
# merged anyway. The page told a reader to fix it by hand, every time.
#
# THE SHAPE IS THE REAL ONE: a target repo with an origin remote, a main checkout
# carrying a human's uncommitted files, and the issue worktree cut from
# origin/main on sana/ask-NNN, which is how linear-worker.sh cuts it. The
# .gitignore lines are that instance's own lines.
#
# NO INSTANCE IS NAMED HERE: this file ships to every instance, and
# validate-separation sweeps skeleton files for live instance names.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONVERGE="${CONVERGE_UNDER_TEST:-$HERE/../converge.sh}"
[ -f "$CONVERGE" ] || { echo "FATAL: no converge.sh at $CONVERGE" >&2; exit 1; }

PASS=0; FAIL=0
ok()  { echo "  PASS: $*"; PASS=$((PASS+1)); }
bad() { echo "  FAIL: $*"; FAIL=$((FAIL+1)); }

WORK="$(mktemp -d)" || { echo "FATAL: mktemp failed" >&2; exit 1; }
case "$WORK" in
  /tmp/*|/private/tmp/*|/var/folders/*|/private/var/folders/*) : ;;
  *) echo "FATAL: mktemp returned an unexpected path: '$WORK'" >&2; exit 1 ;;
esac
WORK="$(cd "$WORK" && pwd -P)" || exit 1
cleanup() {
  case "${WORK:-}" in
    /tmp/*|/private/tmp/*|/var/folders/*|/private/var/folders/*) [ -d "$WORK" ] && /bin/rm -rf -- "$WORK" ;;
    *) echo "cleanup refused: WORK is not a temp dir ('${WORK:-unset}')" >&2 ;;
  esac
}
trap cleanup EXIT

# mk_target <name> <gitignore-body> [workflow-body]  -> echoes the issue worktree
mk_target() {
  local name="$1" ign="$2" wf="${3:-}" main="$WORK/$1/main" origin="$WORK/$1/origin.git"
  git init -q --bare "$origin" && git -C "$origin" symbolic-ref HEAD refs/heads/main
  git init -q -b main "$main"
  git -C "$main" config user.email t@t.invalid; git -C "$main" config user.name t
  printf '%s\n' "$ign" > "$main/.gitignore"
  mkdir -p "$main/.prd-os" && echo '{}' > "$main/.prd-os/config.json"
  if [ -n "$wf" ]; then mkdir -p "$main/.github/workflows" && printf '%s\n' "$wf" > "$main/.github/workflows/validate.yml"; fi
  git -C "$main" add -A && git -C "$main" commit -qm init
  git -C "$main" remote add origin "$origin" && git -C "$main" push -q -u origin main 2>/dev/null
  git -C "$main" fetch -q origin
  # A human's uncommitted work in the main checkout, as on the real instance.
  echo "draft" > "$main/human-notes.md"; echo "# edit" >> "$main/.gitignore"
  git -C "$main" worktree add -q -B sana/ask-999 "$WORK/$1/tree" origin/main
  printf '%s' "$WORK/$1/tree"
}

# receipt_ensure from the shipped file, with its collaborators stubbed so the
# case reads WHICH path it took: TX is the commit transaction that the repo's
# ignore rule refuses; the confirm stub answers as origin would with no receipt.
FN="$WORK/fn.sh"
{ sed -n '/^receipt_not_repo_content() {/,/^}$/p' "$CONVERGE"; sed -n '/^receipt_ensure() {/,/^}$/p' "$CONVERGE"; } > "$FN"
grep -q '^receipt_ensure() {' "$FN" || { echo "FATAL: could not extract receipt_ensure from $CONVERGE" >&2; exit 1; }
ensure() {  # ensure <tree> -> prints "TX=<0|1> MISS=<text>"
  TREE_UNDER_TEST="$1" STATE_DIR="$WORK" bash -c "
    say() { :; }; BRANCH=sana/ask-999; ISSUE=ASK-999; TARGET_REPO=/nonexistent; TX=0
    receipt_tree() { printf '%s' \"\$TREE_UNDER_TEST\"; }
    receipt_lock_take() { return 0; }; receipt_lock_drop() { :; }
    receipt_transaction() { TX=1; }
    receipt_confirm_origin() { RECEIPT_MISS=\"\${RECEIPT_MISS:-origin/\$BRANCH carries no receipt for this head}\"; }
    . '$FN'
    receipt_ensure deadbeefcafe /rec deadbeefcafe 180
    printf 'TX=%s MISS=%s' \"\$TX\" \"\$RECEIPT_MISS\""
}

IGNORED="$(mk_target ignored '# Session transcripts
*.jsonl')"

echo "== control: the receipt add really is refused in this shape =="
echo '{"issue_id":"ASK-999"}' > "$IGNORED/.prd-os/receipts.jsonl"
if ADD_OUT="$(git -C "$IGNORED" add -- .prd-os/receipts.jsonl 2>&1)"; then
  bad "control: git add accepted an ignored receipt, so this suite cannot fail"
else
  grep -q "ignored by one of your .gitignore files" <<<"$ADD_OUT" \
    && ok "control: git add refuses the receipt with the live refusal text" \
    || bad "control: git add failed for another reason: $ADD_OUT"
fi
/bin/rm -- "$IGNORED/.prd-os/receipts.jsonl"

echo "== a repo that ignores receipts and gates on none: not attempted, no miss =="
R="$(ensure "$IGNORED")"
[ "$R" = "TX=0 MISS=" ] \
  && ok "no receipt commit is attempted and no miss is reported" \
  || bad "THE DEFECT: the receipt commit was attempted or a miss was reported ($R)"

echo "== a repo that tracks receipts: attempted as before =="
TRACKED="$(mk_target tracked '*.jsonl
!.prd-os/receipts.jsonl')"
R="$(ensure "$TRACKED")"
case "$R" in TX=1*) ok "the receipt commit is still attempted where receipts are repo content" ;;
  *) bad "a tracked-receipts repo skipped its receipt ($R)" ;; esac

echo "== a repo that ignores receipts BUT gates on them: attempted, miss stays =="
GATED="$(mk_target gated '*.jsonl' 'run: python3 q-system/.q-system/scripts/pr-receipt-gate.py')"
R="$(ensure "$GATED")"
case "$R" in "TX=1 MISS=origin"*) ok "the attempt and the miss stay where a workflow reads receipts" ;;
  *) bad "a gated repo lost its receipt attempt or its miss ($R)" ;; esac

echo "== the human's files in the main checkout are untouched =="
[ "$(cat "$WORK/ignored/main/human-notes.md")" = "draft" ] && git -C "$WORK/ignored/main" status --porcelain | grep -q ' M .gitignore' \
  && ok "human-notes.md and the edited .gitignore are as the human left them" \
  || bad "the main checkout's uncommitted files changed"

echo
echo "-------- $PASS passed, $FAIL failed --------"
[ "$FAIL" -eq 0 ] || exit 1
echo "PASS: converge-receipt-ignored"
