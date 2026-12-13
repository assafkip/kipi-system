# RCA: ASK-4213 hit the 3-round cap with one comment nit left (2026-12-08)

## What happened
- PR #1067 fixed the fail-open in rearm-degraded-approvals.sh archived(). Round 1, 2 and 3 each returned APPROVE WITH NITS (4, 5, then 1 finding). Rounds 1 and 2 findings were all fixed.
- Round 3 left one minor: the comment on the perl alarm over-stated what it bounds. Fixed in commit 71f67dbb, comment only, tests 40/40.
- That push moved the head, so kipi/reviewer-approved is not green on 71f67dbb. A 4th review is refused. mergeStateStatus: BLOCKED.

## Surface cause
A comment-only fix after the last round cannot carry the approval.

## Structural cause
Each round found a new defect in the code the previous round added (exit code, then sibling stall-sweep, then comment accuracy). The ticket's scope was one function; the fix touched two sweeps because the reviewer found the same fail-open twin. Comment claims about timeouts were written without measuring (alarm vs grandchild), so the comment itself needed two rounds.

## Next step
cap-ladder.py opens the successor PR from sana/ask-4213 (head 71f67dbb) for a fresh 3-round budget. Code is final; only review of the comment-only delta remains.

## Action items
- [ ] cap-ladder.py: open successor PR carrying 71f67dbb.
- [x] Spillover rows sp-fc63b8a2, sp-d0a19425, sp-1f34a75c voided (fixed in PR).
