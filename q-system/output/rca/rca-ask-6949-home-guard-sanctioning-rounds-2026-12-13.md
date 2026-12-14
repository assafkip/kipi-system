# RCA: PR #1166 hit its 3-round review cap, each round finding one more unsanctioned writer of the home guard

**Date:** 2026-12-13
**Trigger:** pr-review-agent.sh round 3 on PR #1166 (ASK-6949) returned a major, which reached the round cap
**Surface-fix commit:** pending (this branch, register the home guard in the kipi-update.sh tripwire block)
**Structural-fix commit:** pending (same commit; the test now cuts the producer block out and checks the home guard)

## What happened

PR #1166 added a watched path OUTSIDE every repo to the integrity tripwire:
`$HOME/.claude/hooks/destructive-op-deny.sh`, by absolute path. Every review round
found a different writer of that file that had no way to sanction its write. With
no sanction, `--enforce` (PostToolUse on every Bash call) pages SECURITY and exits 2
on every tool call. Three rounds, three writers, and the third was still open at the cap.

## Surface symptom

Review files `~/.config/kipi/pr-reviews/assafkip_kipi-system__pr-1166-*.md`:

- r1 (161132): "On every already-armed instance the home guard lands as `added` and can never be sanctioned ... pages Slack and exits 2 on every run"
- r2 (162804): "a reviewed update to the home guard pages Slack and exits 2 on *every* tool call, forever, because the one automated writer of that path still cannot sanction it"
- r3 (164009): "a reviewed home-guard install still pages SECURITY and exits 2 on every tool call in every instance tree" (`claude-integrity-tripwire.py:1022`)

## Surface root cause

`kipi-update.sh` (the tripwire block after the q-system rsync) builds `TRIPWIRE_WROTE`
from `.claude/` files plus the instance tripwire's `EXTRA_WATCHED`. It never added
`home_guard_path()`. `install_vendored_hooks` had already written the skeleton's
guard to `$HOME`, and `home_guard_is_reviewed()` compares against the INSTANCE's
pinned remote main, which lags the skeleton. So every instance saw an unreviewed,
unregistered change.

## Structural root cause

### Root cause #1

type: implicit-contract

Adding a watched path creates a contract: every writer of that path needs a
sanctioning path. The PR added the path without listing the writers first. The
writers were: first arming on a tree that is already armed, a manual `--register`,
`install_vendored_hooks` (a reviewed install), and the per-instance update loop
whose remote lags the skeleton. Each round of review found the next writer, one at
a time. This is the same class as PR #85 round 14, where `EXTRA_WATCHED` files
outside `.claude/` were rewritten by the rsync and never registered.

### Root cause #2

type: missing-test

The existing producer-derived test in `test-claude-write-path.sh` checks that the
update block registers every `EXTRA_WATCHED` path. The home guard is not in
`EXTRA_WATCHED` (it is resolved from HOME at call time), so the test could not see
it. The test was keyed to the list, not to the watch set.

## Verification

- Red before the fix: `bash q-system/.q-system/scripts/test/test-claude-write-path.sh` gave `FAIL kipi update leaves the home guard unsanctioned`, `passed=155 failed=1`.
- Green after: same command gave `ok kipi update sanctions the home guard install_vendored_hooks wrote`, `passed=156 failed=0`.
- `python3 -m pytest -q q-system/.q-system/tests/test_claude_integrity_tripwire_provenance.py` gave `17 passed`. That includes `test_register_sanctions_the_home_guard_by_its_path`, the receiving end of the absolute path the update block now passes.

## Contributing factors

- The watch set has two shapes (repo-relative `EXTRA_WATCHED`, absolute home guard) and the update block only enumerates one.
- Each round fixed the writer the reviewer named, not the full writer list.
- The new sanctioning oracle (`home_guard_is_reviewed`) was checked against the skeleton tree, where the remote matches, not against an instance tree, where it lags.

## Fixes shipped

- Surface fix: `kipi-update.sh` tripwire block reads `home_guard_path()` from the instance tripwire (only when it has one) and adds the absolute path to `--register`. Commit pending on this branch.
- Structural fix: `test-claude-write-path.sh` cuts the same block out of `kipi-update.sh`, points HOME at a fixture guard, and fails if the list does not carry it. Commit pending on this branch.

## Action items

- [x] Register the home guard in the kipi-update.sh tripwire block — owner: sana — code
- [x] Red/green test on the cut-out block with a fixture HOME — owner: sana — test
- [ ] Before adding any watched path, list every writer and its sanctioning path in the PR description; pr-review-agent.sh reviewer checks for the list (spillover sp-155066f0) — owner: sana — process
- [ ] Make the watch-set enumeration a single function in the tripwire (repo-relative and absolute) that kipi-update.sh calls, so a future out-of-repo path cannot skip the update block (spillover sp-7641965c) — owner: sana — code

## Lessons

- A new watched path is a contract with every writer. Enumerate writers before the first review, not one per round.
- Test the watch set, not a list that happens to hold most of it.
- An oracle keyed to "this tree's remote" is wrong for a file that a different tree installs.

## Outcome after the cap (fresh agent, 2026-12-13)

cap-ladder.py rung 1 closed #1166 and opened successor #1172 at 506dd255. Its first
review (`assafkip_kipi-system__pr-1172-20261213-170735.md`) found two more majors of
the same class: `apply-claude-changes.sh --root $HOME` is a fifth writer, and the guard
can never be restored, so `--enforce` pages on every tool call. That is the same failure
again, so no fifth patch. Decision: SPLIT. The home guard is removed from this PR and
moves to ASK-7056, one machine-level baseline with one writer. #1172 keeps the remote
pin, the exec-bit check and the branch-switch fix, all reviewed as sound.
`test_the_per_instance_tripwire_never_pages_on_the_home_guard` is red on 506dd255 and
green after the split. Both open action items above move to ASK-7056.
