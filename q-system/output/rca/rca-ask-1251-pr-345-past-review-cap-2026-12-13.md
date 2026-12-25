# RCA: PR #345 (ASK-1251) is past the 3-round review cap, and main cannot be merged into its branch

**Date:** 2026-12-13
**Trigger:** the frozen-list run asked for rebase, the 3 round-5 minors, and a merge. `pr-review-agent.sh 345 --issue ASK-1251 --post --base e877eb4a` at head db2c3f45 printed `REFUSING: PR #345 already has 5 claude review round(s). review cap reached (3)`. No model call was made. Reviews: `~/.config/kipi/pr-reviews/assafkip_kipi-system__pr-345-2026091{3-072752,3-074325,3-083432,3-085155}.md` and `...-20260924-093133.md`.
**Surface-fix commit:** db2c3f45 on sana/ask-1251 (the 3 minors, ASK-1251)
**Structural-fix commit:** none yet. The merge blocker is captured as sp-7e2bacdf, Linear ASK-7020.

## What happened

- 2026-09-13: four review rounds in one day (REQUEST CHANGES, APPROVE WITH NITS, REQUEST CHANGES, APPROVE WITH NITS).
- 2026-09-24: round 5, APPROVE WITH NITS with 3 minors and 3 nits. Nobody applied them.
- 2026-10-02: LGTM closed the PR after 14 idle days.
- 2026-12-13: this run fixed the 3 minors (db2c3f45), reopened #345, and ran the reviewer. It refused at the cap and kickstarted cap-ladder.py.
- The merge of origin/main into the branch hit a conflict in decisions.md. After that was resolved, the commit was refused by the lefthook `receipts-ledger` check, on a file that main itself holds.

## Surface symptom

```
REFUSING: PR #345 already has 5 claude review round(s). review cap reached (3); cap-ladder.py takes this PR
BLOCK: .prd-os/receipts.d/20261109T203824542922Z-receipt-16a1941cb60158a9.jsonl line 1: unknown key(s) ['runtime_receipt']
```

## Surface root cause

- The cap: 5 usable review records exist on disk for PR #345, and the cap is 3. The round cap (ASK-3824) landed after this PR's rounds, so the PR was never stopped at round 3.
- The merge: `receipts-ledger-check.py` reads every fragment in `git diff --cached`. In a merge from a branch cut before 2026-11-09, main's fragment from #704 (4b7f85af) is staged as new. Its `runtime_receipt` key is not in `ALLOWED_KEYS`. Main holds a file that its own gate refuses.

## Structural root cause

### Root cause #1: an APPROVE WITH NITS had no consumer once the worker stopped

type: process

Round 5 approved with minors on 2026-09-24. No job took the minors: the worker had stopped after its attempts, and the PR waited until LGTM closed it. A closed PR is invisible to cap-ladder.py, which reads only open PRs (`find_caps`: "a closed one is history"). So ASK-1251 sat for 80 days with approved, unmerged work and no next actor.

### Root cause #2: a gate that checks content the commit did not write

type: code-defect

The receipts-ledger check asks "is this fragment clean?" when the question for a merge is "did this commit add a fragment?". A fragment that reached main through a GitHub merge (no local hook runs there) is re-checked on every merge of main into an older branch. Measured: 1 of 6 fragments in `.prd-os/receipts.d/` carries `runtime_receipt`.

### Root cause #3: a rule id taken twice on two branches

type: implicit-contract

This branch took RULE-2026-09-13-A/B/C on 2026-09-13. Main gave RULE-2026-09-13-A to ASK-1247 on the same day. Nothing reserves a rule id before merge. The binding test caught it on the merged tree: `[UNBOUND] ask-crm-local-proof: decision RULE-2026-09-13-A does not name ask-crm-local-proof`. Fixed in db2c3f45 by renumbering to D.

## Contributing factors

- The branch was cut on 2026-09-13 and main moved about 3 months, so the merge staged hundreds of main's files, including the fragment the gate refuses.
- Rebase was the first choice, but pushing a rebased branch needs a force push, which the destructive-op hook blocks, and GitHub will not reopen a PR whose head was force-pushed.
- The live machine gained secrets after September (74 unclassified now, 63 then), so the inventory reads RED until a run classifies them.

## Fixes shipped

- db2c3f45: glob_prefix refuses a glob on a scan dir or any ancestor of one.
- db2c3f45: strip_comment opens a comment only at the start of an unquoted word.
- db2c3f45: secret_name_re catches id_rsa-style keys, .pem/.p12/.pfx/.jks and service-account files.
- db2c3f45: ask-crm-local-proof recorded as an OPEN RISK, RULE-2026-09-13-D, renumbered off main's A.

## Lessons

- An approval with minors needs a named consumer the same day, or the PR dies by idle close.
- A gate on committed content must ask what this commit added, not what the tree holds.

## Verification

```
pytest test_secret_reach_inventory.py test_secret_reach_registry_binding.py
  before the fix: 5 failed, 29 passed
  after db2c3f45: 34 passed
mutants on the two code fixes (glob ancestor check, strip_comment): 3/3 killed
pr-review-agent.sh 345 --post at db2c3f45: REFUSING (5 rounds, cap 3), no model call, cap-ladder kickstarted
live inventory at db2c3f45: RED, 176 rows, 74 unclassified, 0 unbound, 0 unreadable
  ask-crm-local-proof row: grants "OPEN RISK, not decided", decision RULE-2026-09-13-D
  74 unclassified: 14 env, 14 assigned in a shell profile, 46 files; 32 under ~/.config/kipi/rule-gate; 0 came from the new key-file pattern
```

## Action items

- [ ] cap-ladder.py (kickstarted 2026-12-13): take PR #345, Fable RCA rung, close it, open a successor PR on sana/ask-1251.
- [ ] linear-worker.sh via ASK-7020 (sp-7e2bacdf): fix receipts-ledger so a merge of main is not refused for main's own fragment.
- [ ] The successor run cap-ladder.py starts: merge origin/main into sana/ask-1251, after ASK-7020.
- [ ] The successor run: classify the 74 live unclassified names, with a decision per authority row (ASK-1251 DoR).
- [x] ask-crm-local-proof recorded as an OPEN RISK, RULE-2026-09-13-D, not decided by an agent.
