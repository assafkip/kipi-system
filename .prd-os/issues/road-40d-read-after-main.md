---
id: road-40d-read-after-main
title: After main is merged in, a review reads only what the change itself did since the last read
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/pr-verdict-lib.sh
  - q-system/.q-system/scripts/test/test-review-read-after-main.sh
  - q-system/.q-system/scripts/test/test-review-delta-round.sh
  - q-system/.q-system/scripts/test/test-review-later-round-scope.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-read-after-main.sh.json
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-review-read-after-main.sh
  - bash q-system/.q-system/scripts/test/test-review-delta-round.sh
  - bash q-system/.q-system/scripts/test/test-review-later-round-scope.sh
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-40d-read-after-main.md
required_reviews: []
bypass_check: "bash q-system/.q-system/scripts/test/test-review-read-after-main.sh"
gate_lifecycle: regression
depends_on: [road-40b-no-test-twice]
deliverables_count: 4
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-56 at=2026-12-24T08:30:39Z -->

> **REPLACED on 2026-12-28 by step S4 of the plan of 2026-12-27. Do not build this issue.**
> S4 compares the PR's own change before and after main comes in.
> The status above still says open, because the merge check knows no word for replaced. The text below is history.
> See "Sixth amendment" in `.prd-os/prds/prd-one-road-2026-12-23.md`.

# After main is merged in, a review reads only what the change itself did since the last read

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: over 7 days, 0 later rounds read the whole change again only because main was merged in, and on the 27 recorded cases the short read shows every line the author changed since the last read and none that only main changed.

A second round reads only the new commits. When main was merged in between, it reads the whole change again. The reason for that rule is real: on PR 821 the short read held only other people's code and went green. So the rule is not removed. The short read gets the right content.

### What was measured, 7 days to 2026-12-24, this repository, Claude with tools

- 406 reads, 106.3 hours. 137 were a second or later round. 51 of those read the whole change again, and 27 of the 51 came after a merge of main: 9.8 hours, a median of 18.1 minutes. A read of only the new commits has a median of 4.8.
- The 27 reads covered 46,120 changed lines. 1,634 of them were new or a solved conflict.
- Found on 1594: 53.9 minutes for 62 lines, on a change that was approved.

### Why the rules of today do not help

- The approval carry (ASK-6902) needs the whole diff of the change to be the same byte for byte. It says no as soon as main touched one of its files, and it only carries an approval. 1 of the 27 cases met it.
- The one read past the cap (ASK-7788) works only at the cap, and it refuses when main was merged in.

### What changes

1. **The comparison.** Git merges main into the last commit that was read, by machine and in memory (`git merge-tree --write-tree`). The reader gets the difference between that result and the new commit. That is what the author did: new commits, solved conflicts, and any edit hidden in the merge commit. Main's own code is not in it. Done by hand on the 27 cases it worked on 27, and 8 of them had a conflict.
2. **Where the two meet.** The reader also gets the names of the files that both main and the change have edited since the last read, with main's part of them. A change can break there with no conflict.
3. **Nothing of its own changed.** An approval is carried as today, with today's conditions. When main touched one of its files, there is a short read of the files of point 2. An empty difference is never an approval by itself.
4. **The whole change is still read** when the last read is not usable, when the history was rewritten, when git cannot make the comparison, or when the difference is larger than half of the change. The reason is printed.
5. **The same content everywhere.** The prompt, the file list that picks the seat, and the rule that drops findings outside the new part all use this one comparison. One function makes it.
6. **The cap.** The one read past the cap uses the same comparison, so a merge of main does not close an approved change. The cap itself stays at 3.

One mutant for each decision point, and each must turn a named test red: (1) main's code is in the short read; (2) a solved conflict is not in it; (3) an edit hidden in the merge commit is not in it; (4) an empty difference gives an approval; (5) a failed comparison goes on as a short read; (6) a rewritten history goes on as a short read; (7) files that both sides edited are not named; (8) the finding rule still uses the old range, and drops a finding on a solved conflict.

The first required check is a new test file. Commit it red before the code. Its history is built with real git merges, one of them with a conflict.

RUN step (the deployed path, output kept): the 27 cases through the new comparison, then replays of the cases in which the whole read found a major. Each major that its command proves must be in what the short read shows, or have been there at the read before. Then `review_minutes.py report --days 7` from the pinned checkout. The reads, the model and the dollars are told before the replays start. Dry run: the new comparison on 1594.

If the short read misses a proven blocker, it does not ship.

Linear ticket: ASK-7973. Size: small.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] After a merge of main the reader gets the new commits, the solved conflicts and the edits in the merge commit, and none of the code that only main changed
- [ ] Files that both sides edited are named, and an empty difference is never an approval by itself
- [ ] Every doubtful case still reads the whole change, and prints why
- [ ] The seat choice, the finding rule and the read past the cap use the same comparison
