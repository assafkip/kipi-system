#!/usr/bin/env bash
# Uncommitted work in the shared checkout does not stop the fleet's daily sync (ASK-7953).
# What runs, and why: pinned_sync_fixture.sh.
#   control   a clean shared checkout: syncs on BOTH versions, so a red below is the planted state
#   a   RED   an untracked file under .claude/rules/ in the shared checkout
#   b   RED   a modified tracked file under plugins/
. "$(dirname "${BASH_SOURCE[0]}")/pinned_sync_fixture.sh"

case_control() {
  new_case; move_main 1; git -C "$C/shared" pull -q
  run_job; expect_synced "control clean shared checkout"
}
case_a() {
  new_case; move_main 1; git -C "$C/shared" pull -q
  echo mine > "$C/shared/.claude/rules/new-rule.md"
  run_job; expect_synced "a untracked rule file"
  expect_kept a "$C/shared/.claude/rules/new-rule.md" mine
}
case_b() {
  new_case; move_main 1; git -C "$C/shared" pull -q
  echo mine > "$C/shared/plugins/demo/README.md"
  run_job; expect_synced "b modified plugin file"
  expect_kept b "$C/shared/plugins/demo/README.md" mine
  [ "$(git -C "$C/inst" show HEAD:plugins/demo/README.md 2>/dev/null)" = mine ] \
    && bad "b: the unreviewed edit reached the instance" || ok "b: the unreviewed edit did not reach the instance"
  # The pinned run still arms a newly committed job, and points it at the shared checkout.
  grep -q "$C/shared/q-system" "$C/home/Library/LaunchAgents/$PLAIN.plist" 2>/dev/null \
    && ok "b: a new job was armed from the shared checkout" || bad "b: the new job was not armed from the shared checkout"
}

run_cases "$@"
