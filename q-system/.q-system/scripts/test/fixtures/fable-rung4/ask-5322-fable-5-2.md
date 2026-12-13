SURFACE: The branch sana/ask-5322 never moved off commit b118c7b61f5c across four PRs (915, 919, 920, 922), so the same commit was reviewed four times and got REQUEST CHANGES each time.
- The ledger has rework and escalated-rework keys for all four PRs, every one suffixed with b118c7b61f5c.
- The only recorded failure reason is "claude run failed rc=143" (SIGTERM) at 2026-11-28T08:26:53Z. That is six hours before PR 922 opened at 14:34Z, so the reason the rework on 922 failed is not recorded.
- Missing evidence: the diff, the commits, CI on 922, the five review findings (2 major, 3 minor, held only in a file on the reviewer machine), the end of the spec and the end of the cap-ladder close comment.
- Because of those holes, I cannot say what the two major findings are or whether CI was red.

STRUCTURAL: The retry guards are keyed by PR number plus head SHA, so closing a PR and opening a new one on the same commit hands out a fresh rework and escalation budget.
- "rounds" reads 1 after four PR cycles, so the review-rework path does not appear to feed the counter that MAX_ATTEMPTS reads. This is read from the key names, not from the code.
- Nothing compares the head SHA to the last reviewed SHA before asking for another review.
- A rework run that dies without pushing a commit is treated the same as one that pushed.
- The packet builder ran git from a scratchpad directory that is not a checkout (exit 129 and 128), so this RCA had no diff. That is the same class of fault as defect 1 in the spec.
- The ticket bundles three independent defects into one run. That fits a run killed by SIGTERM, but the packet does not prove a timeout.

STOP: Opening another PR from sana/ask-5322 at b118c7b61f5c and requesting another review.
- That exact move ran four times and returned the same verdict each time.
- The second thing not to repeat is one whole-ticket claude rework session against all five findings. The recorded one was killed with rc=143 and pushed nothing.

NEXT: Read the five findings and the changed file list, then map each finding to one of the three defects so each sub-ticket starts with its own findings.
- Findings: `cat ~/.config/kipi/pr-reviews/assafkip_kipi-system__pr-922-20261128-064414.md`
- Changed files: `gh pr diff 922 --repo assafkip/kipi-system --name-only`
- The close comment says rung 4 already chose SPLIT for ASK-5322. A search for existing sub-tickets comes first, so this split does not create duplicates: `gh pr view 922 --repo assafkip/kipi-system --comments` shows the full comment.

REFUTE: `gh pr list --repo assafkip/kipi-system --state all --head sana/ask-5322 --json number,headRefOid,state,closedAt`
- If PRs 915, 919, 920 and 922 show different headRefOid values, the head did move and this diagnosis is wrong.
- If `grep -n "rounds" ~/projects/kipi-system/q-system/scripts/converge.sh` shows the review-rework path bumping rounds, the STRUCTURAL claim is wrong. That path is a guess, since the packet only names converge.sh without its directory.

DECISION: SPLIT
SUBTICKET: cap-ladder RCA finds the claude binary under launchd :: fable-escalate.py with kind rca resolves claude by absolute path under the com.kipi.cap-ladder PATH, proven by one kickstarted run that writes a ledger row with fable_ok true and a non-empty rca_path.
SUBTICKET: RCA rung refuses to advance without an RCA file :: cap-ladder.py records rung 1 as failed and raises one alert when no RCA file exists, proven by a test where an empty rca leaves the rung not taken.
SUBTICKET: converge exit 7 for no verdict bumps the attempts ledger :: converge.sh calls bump-attempt on the GATE=20 no-verdict exit so MAX_ATTEMPTS=3 in linear-worker.sh trips, proven by a test with three no-verdict exits and no fourth dispatch.
SUBTICKET: Rework budget keyed by issue and head SHA, not PR number :: a new PR on an unchanged head gets no fresh review or rework budget and a rework run that pushes no commit bumps rounds, proven by a test that replays the ASK-5322 ledger row and refuses the second PR.
