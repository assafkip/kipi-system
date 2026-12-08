# RCA: ASK-4346 PR #1045 stopped at the round cap

**Date:** 2026-12-08
**Trigger:** review round cap (3) reached on PR #1045 with the required `kipi/reviewer-approved` status still FAILURE.

## What happened
- The ticket claim (one grant covers all MCP ops) was not real on main: the tracked hook already scopes MCP grants. The real hole was the installer, which reverted the scoping on re-run. PR #1045 fixes it.
- Round 1: 5 findings (4 fixed, 1 rejected). Round 2: 3 findings (2 fixed, 1 rejected). Round 3: 2 minors, fixed.

## Surface symptom
- PR #1045 is open at head e639c232. Round 3 verdict was APPROVE WITH NITS, both nits fixed afterwards, but the required status never went green and round 4 is refused.

## Surface root cause
- The three review runs used the brief's command, which has no `--post`. pr-review-agent.sh defaults to a dry run: it records a verdict but does not set `kipi/reviewer-approved`.

## Structural root cause
- type: process
- The brief's review command omits `--post`, so every builder following it reaches the cap with an approve that was never posted. A second layer: each fix to the installer drew a new finding because the first version was layered (hash scope, idempotency key, comment handling) instead of one anchored whole-line match, and my first comment-spoof fixture could not fail.

## Verification
- Ran `test-capability-installer-mcp-scope.sh`: 9 ok, 25 of 25 runs green after the flake fix. Ran `test-capability-token-wiring.sh`: ALL TESTS PASSED.
- Ran five mutants (hash line, idempotency key, comment strip, deny message, line anchor); each turned the test red, then restored.
- Ran `pr-review-agent.sh 1045 --post --base a953e406`: output "REFUSING: ... review cap reached (3); cap-ladder.py takes this PR".

## Contributing factors
- CI miss: `validate` failed on `test_install_claude_hooks.py::test_this_prs_hook_is_accepted_over_mains_installed_copy`. The branch was cut before main changed the hook (#1044), and that test compares the branch hook with origin/main's reference, so the stale base read an env variable (`rest`) main no longer has. I changed no hook. I never looked at `validate` because I only watched the review status. Fixed by merging origin/main: that test passes (1 passed) and the new test is still 9 ok.
- A `grep -v | grep -q` under `set -o pipefail` flaked about 1 run in 7 (SIGPIPE); the first green was luck.
- Fleet load (53 claude processes) made each round take 8 to 14 minutes.

## Fixes shipped
- Installer emit_deny template scopes the grant to tool name plus sorted tool input, keeps the Write/Edit guidance, and matches the integration on the whole `if ...; then` code line (PR #1045).
- New test declared in `q-system/.q-system/capability/expected_tests/` so CI runs it.

## Action items
- [ ] `cap-ladder.py` (woken now): get an APPROVE posted on head e639c232 so auto-merge lands PR #1045.
- [ ] Program lead: add `--post` to the brief's review command for builders.

## Lessons
- Check every required check on the PR head (`gh pr view --json statusCheckRollup`), not only the reviewer status, before reporting.
- A dry-run verdict gates nothing. Pass `--post` on the review that is expected to approve.
- Repeat a new shell check many times before trusting one green run.
