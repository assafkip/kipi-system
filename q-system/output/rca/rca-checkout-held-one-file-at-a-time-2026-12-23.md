# RCA: three merged fixes did not move the consulting checkout

**Date:** 2026-12-23
**Trigger:** ASK-7953. The founder, 2026-12-23, by voice: "we fixed that merges happen consistently all across all repos, and stuck work always gets done and doesn't stay stuck. How did this not get applied here?"
**Surface-fix commit:** the ASK-7953 commit on this branch (`checkout-follow.py`, `checkout-follow.json`)
**Structural-fix commit:** the same commit. The rule changed from "one bad file holds the checkout" to "one bad file holds itself".

Problem-class: C09
Whole fix: `checkout-follow.py` decides each conflicted, staged or edited file by itself, so no file can hold the commits that do not touch it, and a committed conflict ends by this script after 24 hours. The live number is the behind count in the follow job's own row for `ASK_AI_consultant`: 147 today, must read "now 0 behind".

## The answer to his question

- The merge and stuck-work fixes read pull requests and tickets. A checkout on this laptop is neither, so none of them could see it.
- One job moves the checkout. It refused all 147 commits whenever one file was in the way.
- Each fix removed one file from the way. The next file held everything again.

## What happened

`com.kipi.checkout-follow` runs every 5 minutes. Its last `ok` for the consulting checkout was 2026-12-15 at 10:31 AM Pacific. On 2026-12-23 at 2:23 PM the checkout was 287 ahead and 147 behind. Sessions there ran gate code and settings from before December 16.

The December 22 RCA (`rca-consulting-main-checkout-stale-2026-12-22.md`, lines 29 to 35 and 41 to 42) already names the three stacked holds and the unmerged skeleton carries. This document adds why its fixes did not move the checkout.

## Surface symptom

`~/.local/state/kipi/kipi-system/logs/checkout-follow.out.log`, times in UTC:

```
2026-12-22T20:58:25Z conflict: 126 behind ... .prd-os/receipts.jsonl, luar_env_backend.py, linear-worker.sh
2026-12-23T00:52:18Z staged: 132 behind ... the index has staged changes git merge refuses on: q-consult/pipeline/whatsapp_alert.py
2026-12-23T18:59:57Z conflict: 143 behind ... luar_env_backend.py, linear-worker.sh, rca-repair-all-lanes-two-review-rounds-2026-12-17.md
```

## Surface root cause

A different file each time. The first row was cleared by code. The second then appeared. The third brought back two files that had already been solved, because one new file joined them.

## Why each fix let this case through

- **kipi-system #1484** (December 22, 2:47 PM). It taught the job that `receipts.jsonl` is append-only. The exit: two other conflicts remained, and any one conflict held everything.
- **kipi-system #1488** (December 22, 4:50 PM). It kept the skeleton's own bytes on the other two. It worked: the 00:52 row above no longer says conflict. The exit: the next check was "is anything staged", and one staged file held everything. Then at 10:57 AM on December 23 consulting #1113 landed an RCA that was also committed locally. The two copies differ by one final newline. `skeleton_keep_args()` was all or nothing, so that file also switched off the answer for the two solved ones.
- **consulting #1099 and #1100**. They keep a runner in use from being pruned and move two jobs off this checkout. Neither changes what the follow job does. They could not have moved it.
- **kipi-system #1486**, the `pr-owner.py` change. The December 22 RCA calls it not built. It merged that same day at 4:01 PM. Consulting carry #1086 is now reviewed early and never closed. The exit: its review is red, and the named next actor for a red carry is the next `kipi-update.sh` run. That run aborted (root cause 3).
- **kipi-system #1492**, which repeats the page every 20 hours. The exit: `staged` and `dirty` pages are refused at the ticket door on purpose (`checkout-uncommitted` in `ticket-producers.json`, consumer null), because no builder may touch a person's files. The hold ended as a log line, and no script acts on a log line. ASK-7953 sat in Backlog.
- **Merge and stuck-work jobs** (`pr-owner.py`, `cap-ladder.py`, `pr-restack.py`, the stall sweeps). The exit: their input is a PR or a ticket. This was a folder.

## Structural root cause

### Root cause #1: one file's answer decided for every file
type: code-defect

`merge_follow()` had three gates in a row: committed conflicts, staged files, edited files. Each returned at the first path it could not settle. A true `git merge` also refuses on any staged path, even one it does not touch. So the hold was as wide as the checkout, whatever its cause.

### Root cause #2: a hold had no end
type: process

Nothing in the job acted on a hold as it got older. It said the same line again. The only way out was that a person or an agent edited that checkout by hand, and the standing rule forbids agents from doing that.

### Root cause #3: the daily skeleton sync aborts on one uncommitted rule file
type: process

`q-system/output/lessons-daily.log`, 2026-12-23: "ABORT: the skeleton's .claude/ or plugins/ is not committed ... `.claude/rules/three-patches-then-rca.md`". The file was written in the shared checkout on December 22 at 6:06 PM and is not on origin/main. So no instance got a sync today, and carry #1086 still has its December 22 head. The same shape as root cause 1: one file stops everything. Not fixed here.

### Root cause #4: the class that names this problem could not see it
type: process

C09 in `problem-classes.json` read one log for one phrase, "could not advance". That phrase has printed once, on 2026-12-16. So `problem_classes.py status` said `seen_7d=0`, and the 7-day rule was due to close the class. In the same week the follow job logged 152 refusals for this checkout. Fixed here: C09 now also reads the follow job's summary line, and any held target keeps the class open.

## What acts on a held checkout now

- Conflicting commits: `checkout-follow.py`, 24 hours after the first refusal.
- A staged or edited file: `checkout-follow.py`, in the same 5-minute run. It never holds the checkout.
- An edit that collides with origin: `checkout-follow.py` moves everything else. After 24 hours it files one ticket that asks for a PR with his lines. The real ticket door accepts that page (tested). When the PR merges, the next run takes the merged file.
- Four other instances (two are private client or case work): nothing picks this up. They have local commits, they are in `ff` mode, and `--ff-only` can never move them. This change does not cover them. The switch is `mode: merge` in their policy rows, now that merge mode is safe around edited files. Each row needs the same replay first.
- One target that is gone and one with no upstream: nothing acts, and nothing can fall behind there. They do not keep C09 open.
- C13 and C14 still have no symptom line, so they can neither stop work nor close. That is a different change and is not made here. Nothing picks this up.

## Contributing factors

- Every fix was measured on the hold it aimed at. None was replayed on the whole checkout with its staged and edited files.
- Two edited files are generated (`fingerprint.json`, `style-thresholds.json`). A line merge of two runs gives numbers no run produced.

## Decisions: the one writer for each kind of file

- **Skeleton files:** `kipi-update.sh` writes them here. On a conflict the local copy stays when its bytes are the skeleton's own. The carry PR is how they reach origin. It is no longer needed for the checkout to move.
- **Session documents** (`q-system/output/`, `q-system/memory/`): the instance's own sessions. The local copy stays.
- **All other committed code:** a PR on origin. A local commit that conflicts holds for 24 hours, then the job takes origin's file and keeps a copy of the local one.
- **A staged or edited file:** the person. If origin already has the edit, origin's file is taken. If the lines do not collide, both are merged. If they collide, his copy stays as it is and the checkout moves around it.
- **`exemplars.jsonl` and `corrections.jsonl`:** rows with an id, written by live jobs and by PRs. Merged per row. A row changed on both sides is left as his.
- **`fingerprint.json` and `style-thresholds.json`:** `voice.py` generates both from the exemplars. They stay with the rows on disk, and `voice.py` recomputes them only when they are stale.
- **`feed.xml`:** origin stopped tracking it. The file on disk stays.

## Fixes shipped

- `checkout-follow.py`: the merge commit is built without touching the checkout, and the checkout then fast-forwards to it. Git leaves a file alone when its index entry is already the target's, so a staged or edited file stays on disk where it is.
- `checkout-follow.json`: names the two row ledgers and the two generated files for the consulting row.
- Hold 1 (commits that conflict), hold 2 (a staged file) and hold 3 (edited files) are each settled by the rules in the section above.

## Was the whole fix already built?

- Searched consulting history for a per-file merge: `follow_main_dirty.py`, 2026-12-13, removed in consulting #947 when `checkout-follow.py` took over. It merged file by file but still refused the whole move on one conflict. Its idea is reused. Its rule is not.
- Searched origin/main for `is_skeletons`, `merge=union` and `is_sync_pr`: all three exist and are reused, not copied.
- Control: the same search finds `RESAY_S`, which is known to be there.

## Control

- The deployed code, on a replica of the checkout with the same HEAD, origin and 40 changed files, gives the same 3-path conflict row as the live job. So the replica shows the real hold.
- The new code on the same replica moves. Only the code differs between the two runs.

## Verification

- Ran the deployed code on the replica. Got `conflict: 147 behind`, 287 ahead and 147 behind after it.
- Ran the new code on the same replica. Got `ok: merged 147 commits from origin/main, now 0 behind` in 6 seconds.
- Compared all 40 of his files with their copies after the move. Got 39 byte for byte unchanged. The one changed file is the staged one: it now holds origin's version, which has all 6 lines he had staged. The 4 absent lines are lines origin deleted.
- Ran the follow job's test files. Got every test passing on this branch.
- Ran 15 mutants, one for each decision in the new code. The first run let 3 live. Changed or added a test for each and ran those again. Got all 15 caught, and the unmutated control passed.
- Not run: the live checkout. The follow job runs from a tree pinned to origin/main, so it moves only after this merges.

## Action items

- [x] Each file is decided by itself in `merge_follow()`. Owner: Sana. Type: code
- [x] A committed conflict ends by `checkout-follow.py` after 24 hours. Owner: Sana. Type: code
- [x] A file kept back for 24 hours is paged as a PR a builder can open, and the job takes the merged file by itself afterwards. Owner: Sana. Type: code
- [x] The real cases from this checkout are tests in `test_checkout_follow_one_file_ask_7953.py`. Owner: Sana. Type: test
- [x] C09 reads the follow job's own summary line. Owner: Sana. Type: detection
- [ ] Replay the four `ff` instances and switch their rows to `merge`. Owner: the session that merges this PR assigns it. Type: code
- [ ] Give C13 and C14 a symptom line. Owner: the session that merges this PR assigns it. Type: detection
- [ ] Read the first live row after the merge and run the byte check on his files. Owner: the session that merges this PR. Type: process
- [ ] The uncommitted rule file that aborts the daily sync has to land on main or leave the shared checkout. Owner: the session that wrote it on December 22. Type: process

## Lessons

- A fix for a stacked hold is done when a replica of the whole thing moves, not when its own line leaves the log.
- An all-or-nothing rule makes the rarest file decide for the most common one.
- A job that repairs pull requests does not repair folders. Ask what each repair job reads before saying stuck work is covered.
