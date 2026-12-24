# RCA: an approved pull request gets a new commit and loses its approval

**Date:** 2026-12-24
**Trigger:** the problem-class gate held the first commit of ASK-7973 for class C01, 10 patches and 22 fix PRs
**Surface-fix commit:** this PR, `prepush-approved-head.py`
**Structural-fix commit:** pending, `road-14-one-light` of the One Road plan

Problem-class: C01
Whole fix: one script answers for the review state of a commit (`road-14-one-light`), and a commit that was approved stays the head until it merges (this PR). The live number is `problem_classes.py number C01`, 29 on 2026-12-24, which must reach 0.

## What happened

An approval belongs to one commit. After it, the branch often gets another commit. The approval no longer counts for the new one, so a reviewer reads again. In 3 days, 20 of 92 later review rounds in this repo followed a read that asked for nothing, with green tests.

## Surface symptom

The class prints this in `linear-worker.log`:

```
converge[ASK-7913] round 2: PR #1658 reads 'APPROVE', but that verdict was recorded at 5cea243e and the head is now 5827a7f4 -- the code at the head was never reviewed. NOT done; re-reviewing.
```

## Surface root cause

Two kinds of commit land on an approved head.

- The system's own record. 7 of the 9 separate cases in that log are converge's receipt commit, which it writes because the approval came.
- Work nobody asked for. 12 of the 20 re-read pushes of the last 3 days changed code or plan text: repairs of minors, new work after a clean read. In the log it is 2 of 9, both a merge of main.

## Structural root cause

### Root cause #1

type: implicit-contract

"Approved" means "this commit". Nothing told the places that write commits. Every earlier fix worked on the other side: after the head had moved, it asked how much of the approval could be saved. Carrying, re-reading at the cap, a new PR at the same head and the closed-PR check are all repairs of a head that should have stayed still.

### Root cause #2

type: process

"Do not push minors after an approval" was written down as advice in several places. A session or a runner that has a finding in front of it repairs it. Advice does not stop that, a refused push does.

### Root cause #3

type: implicit-contract

Several scripts each work out the review state from records, statuses and PR numbers. That is why the receipt commit is a new head for one of them and no change for another. This PR does not end that. `road-14-one-light` does.

## Why the earlier RCAs did not end it

- `rca-pr-912-approved-head-red-at-cap-2026-11-28.md` is about an approval over a red required check. Its actions are about tests, not about the head that moves.
- `rca-consulting-prs-no-reviewer-2026-12-23.md` is about a reviewer that ends without a verdict.
- `rca-ladder-successor-same-head-2026-12-21.md` is about state that a new PR number loses.

Each one took one place where the state got lost. None asked why the head moves.

## Is the whole fix already built?

Searched on origin/main cc3ed7697.

- `git grep -lE 'one_reviewer_light|one-reviewer-light'` over .py, .sh and .yml: no file. Control: `git grep -l approval_carry_paths` finds `pr-review-agent.sh`, `pr-verdict-lib.sh` and its test.
- A stop at the push: lefthook.yml `pre-push` held one step, the capability gate. No script refuses a push for an approval.

## Verification

- Ran the rule on the 20 pushes: 12 refused, 8 through. The 12 rounds took 335 minutes from the end of the approving read to the end of the next.
- Ran it on the 9 cases of the class's own log: 2 refused, 7 through as the order's own records. So this PR ends one source, not the class.
- Ran it on 15 open approved PRs with a made-up change and no push: 9 refused, 6 through (3 with a conflict, 2 with a red test, 1 refused by another reviewer).
- Ran `pytest test_prepush_approved_head.py`, which makes real pushes through the real lefthook: 25 cases. Seven deliberate breaks, one per decision, each turned its test red.

## The price

In 4 of the 20 rounds the next read found a major.

- 1606 and 1620: the pushed repair of a minor brought it in. The rule stops these.
- 1570: the push held only the order's record, so the rule lets it through.
- 1345: the major was there at the approval and the first read missed it. With the rule it would have reached main unread. That is 1 in 12, and it is the price.

## Contributing factors

- The findings of an approving read are printed next to the ones that block, so they look like work to do now.
- The 3-round cap counts the extra read, so a minor could cost a PR its last round.

## Fixes shipped

- Surface fix: `prepush-approved-head.py` in the `pre-push` hook, for session lanes and the fleet worker alike.
- Structural fix: pending, `road-14-one-light`.

## Action items

- [ ] Merge this PR and read one real refusal from a lane's push — owner: Sana lane ASK-7973 — type: gate
- [ ] One script answers for the review state, and the order's own records are no new head for it — owner: the One Road session, `road-14-one-light` — type: code
- [ ] Count refused pushes and majors found on main in PRs that merged at their first approval, 7 days after the merge — owner: Sana lane ASK-7973 — type: process

## Lessons

- When a repair keeps getting lost, ask what moves the thing, before asking how to carry the state over.
- A rule about when not to push belongs in the push.
