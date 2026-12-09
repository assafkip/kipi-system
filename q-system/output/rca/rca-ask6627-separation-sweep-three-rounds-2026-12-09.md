# RCA: PR #1074 (ASK-6627 separation sweep) reached the 3-round review cap

**Date:** 2026-12-09
**Trigger:** PR #1074 got round 3 at head b7e7466c: APPROVE WITH NITS (one minor, one nit). The fixes were pushed after round 3.
**Next actor:** cap-ladder.py takes the capped PR. It decides the merge path, since a push after round 3 voids `kipi/reviewer-approved`.

## Summary

- Round 1: REQUEST CHANGES. Major: renaming the client token inside `proposals/g13-investigations-agents.json` broke the lines that file quotes from live agent files. Minors: a fixture dir and cwd mismatch, a deleted launch exclude, a commit subject overstating the result.
- Round 2: REQUEST CHANGES. The round-1 fix escaped the token as a JSON unicode escape. Major (nonblocking): that blinds the three raw-byte gates to the file with no record of why.
- Round 3: APPROVE WITH NITS. The round-2 fix pinned the escape in a test. Minor: the test checked the raw bytes for `/Users/`, so an escaped path would pass. Nit: an unrelated escape-count assertion.
- Fixed after round 3 (test-only, 4 tests green): the check now reads the decoded proposal, and the count assertion is gone.

## Surface symptom

Three review rounds on a mechanical rename sweep; each fix opened the next finding on the same one file.

## Surface root cause

The sweep renamed the client token inside `proposals/g13-investigations-agents.json`, a file whose text is applied into live agent files and quotes lines from them.

## Structural root cause

The lead's constraint (do not widen the gate's exclusions) conflicts with the file's purpose: the gates match raw bytes and the proposal needs the real token. Rename, escape and runtime join each trade one defect for the next.

type: implicit-contract

## Verification

Ran `pytest tests/test_g13_agent_pivot_sections.py`: 4 passed. Ran a planted-literal and a planted-extra-mention mutant against the new test: both caught. Decoded proposal equals the origin/main file (a==b True). Round 3 reviewer replayed it and approved with nits; the two nits are fixed after that review.

## Contributing factors

- Round 1 sed ran before reading `apply_claude_changes.py` and the proposal `reason` field.
- The reviewer's round 2 major came after round 1 directed the escape (the reviewer said so in round 3).

## Fixes shipped

- Proposal restored byte-for-byte in decoded form, token as a JSON escape.
- Test pins the escape and checks the decoded text for home paths.
- Fixture session dir renamed to match its cwd.

## Action items

- [x] Proposal restored and pinned (test_g13_agent_pivot_sections.py).
- [ ] cap-ladder.py decides the merge path for PR #1074 (a push after round 3 voids the reviewer status).
- [ ] Program lead: delete or rename the user-scope tombstone rule file, then re-add a named exclude. Outside the repo.
- [ ] Program lead: the capability gate RED on `declared_inert` rows keeps `validate-separation.py 1` at exit 1; its owning agent lands it before the Nightly rerun.

## Lessons

Read the consumer of a file before sweeping it. A file that quotes live text is production content, not a fixture.
