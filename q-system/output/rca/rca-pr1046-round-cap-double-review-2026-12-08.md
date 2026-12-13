# RCA: PR #1046 hit the review cap with its last commit unreviewed

**Date:** 2026-12-08
**Trigger:** pr-review-agent.sh refused round 3 of PR #1046 with "review cap reached (3)" after two real review passes.

## What happened
- I opened PR #1046 and launched its review in a backgrounded command, then launched the same review again by hand.
- Both runs wrote a usable review file, four seconds apart.
- Round 2 found three minors; I pushed fixes and asked for round 3. The reviewer counted three usable rounds and refused.

## Surface symptom
The head of PR #1046 shows `kipi/reviewer-approved: pending, review cap reached (3)`. The approved head is one commit older.

## Surface root cause
One review pass was counted as two rounds, because two concurrent runs each wrote a usable review for the same PR and head.

## Structural root cause
type: process

Nothing refuses a second concurrent review of one PR and head. The ASK-6052 reuse guard only reuses a verdict that is already on disk for an unmoved head; two runs that start before either finishes both pass it. The cap then counts files, so each run spends a round.

## Verification
Observed: `ls ~/.config/kipi/pr-reviews | grep pr-1046` lists `pr-1046-20261208-122653.md` and `pr-1046-20261208-122657.md` four seconds apart, then the round-2 file `...124752.md`. The round-3 call printed "REFUSING: PR #1046 already has 3 claude review round(s)". Ran `gh api .../commits/<head>/status`: the head carries `pending`.

## Contributing factors
- The backgrounded launch printed nothing for minutes, so I could not tell it was running and started a second.
- No `ps` check for a running `pr-review-agent.sh <pr>` before a manual launch.

## Fixes shipped
- Handoff, no code: `q-system/.q-system/scripts/cap-ladder.py` takes the capped PR and opens a successor with fresh rounds. It is the named next step and needs no human.
- For the rest of this run: every review launch is preceded by a `ps` check for the same PR.

## Action items
- [ ] cap-ladder.py opens the successor for PR #1046 and runs its reviews (script: cap-ladder.py).
- [x] A `ps` check for a live `pr-review-agent.sh <pr>` before every manual launch (applied for the rest of this run).
- [ ] pr-review-agent.sh refuses a second concurrent run on one PR and head (reported to the program lead, not filed).

## Lessons
- A review launched in the background counts a round the moment it writes. Check for a live run before a second launch.
- A concurrent-run refusal inside pr-review-agent.sh would remove this class. Reported to the program lead as one line, not filed.
