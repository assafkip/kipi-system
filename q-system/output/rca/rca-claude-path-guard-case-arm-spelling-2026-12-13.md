# RCA: PR #1149 (ASK-6124) reached the 3-round review cap on a case-arm spelling, the same class that capped PR #1148

**Date:** 2026-12-13
**Trigger:** round-3 review of PR #1149 at head fd4569ba, verdict REQUEST CHANGES. Review: `~/.config/kipi/pr-reviews/assafkip_kipi-system__pr-1149-20261213-093253.md`
**Prior RCA:** `q-system/output/rca/rca-claude-path-guard-shell-grammar-creep-2026-12-13.md` (PR #1148 cap)
**Surface-fix commit:** none. Round 4 is not started (fleet cap). Next actor: `cap-ladder.py` (com.kipi.cap-ladder), rung after rca.
**Structural-fix commit:** none yet (see action items).

## What happened

PR #1149 is the cap-ladder successor of #1148 on the same branch, `sana/ask-6124-read-only`.

- Round 1 (cap-ladder.py's own review, head 0f1c311e, opened before bee63393 was pushed): repeated #1148's round-3 findings. Its requested fix was the one bee63393 already made: remove all `case` handling.
- Round 2 (head bee63393, delta 031387fd..bee63393): major, non-blocking by itself. With case parsing gone, `case x in a) sh -c 'touch .claude/x';; esac` and `case x in a) python3 -c "open('.claude/x','w')";; esac` pass. origin/main leaks both the same way. FIX-IN-PR raised it to REQUEST CHANGES because the file is in the diff. This round ran without `--post` (my error), but the verdict record was written, so it counted.
- Round 3 (head fd4569ba, delta bee63393..fd4569ba): fd4569ba refused any stage whose first token is `case` or matches `^[^()]*\)` and names `.claude`. The reviewer showed that bash's legal `(PAT)` arm spelling is missed: `case x in a) cat z;; (b) sh -c 'touch .claude/x';; esac` exits 0.

## Surface symptom

```
case x in a) cat z;; (b) sh -c 'touch .claude/x';; esac
fd4569ba guard  rc=0
```

## Surface root cause

`claude-path-write-guard.py` `_stage`, the arm check added in fd4569ba: `re.match(r"^[^()]*\)", tokens[0])`. A token that starts with `(` never matches, so the `(b)` arm is not seen as an arm and its `sh -c` runs unjudged.

## Structural root cause

### Root cause #1: the round-2 fix was still a spelling match, inside a class the prior RCA had already named

type: process

The #1148 RCA said that `case` has no grammar here, and that each arm shape is a new bypass. Round 2 of #1149 still needed a refusal. I wrote it as a pattern on the arm token, so it was one more spelling. It was not a refusal keyed on the construct. bash allows `PAT)` and `(PAT)`. I covered one. This is "N patches = a single authority" again, the second time on the same ticket.

### Root cause #2: the negative control enumerated only the reviewer's shapes

type: process

The fd4569ba tests pinned four shapes. All of them leaked on bee63393, and that proved the test can fail. I did not read the bash grammar for `case` items, which is where `(PAT)` is defined. The #1148 RCA lesson was to "probe the siblings of every shape the reviewer named". It was applied to the multi-line sibling and not to the syntax sibling.

## Contributing factors

- I ran round 2 without `--post`. The dry run still wrote the verdict record and used a round.
- cap-ladder.py started a review of the old head while I was pushing, and that used round 1 on a commit already superseded.
- The guard is a token walker. Any refusal written as "first token looks like X" has as many holes as X has spellings.

## Fixes shipped

- bee63393: removed all `case` parsing (per the #1148 RCA). Both #1148 round-3 findings closed.
- fd4569ba: refuse a `case` header or `PAT)` arm naming `.claude`. Closes the round-2 shapes and sp-1312144e. Misses `(PAT)`.

## Lessons

- When a construct cannot be parsed, refuse it at the COMMAND level on a keyword. Do not refuse it per stage on a token spelling.
- A dry-run review is still a round. Pass `--post` on every reviewer run that counts.

## Verification

- fd4569ba: guard pytest 14 passed, `test-claude-write-path.sh` 155/0, `probe_guard.py` 27/27, `test_hook_fail_closed_population.py` 115 passed. The four new write controls all leak against bee63393 (negative control held).
- Proposed surface fix, measured on a scratchpad copy, not pushed: regex `^\(?[^()]*\)` makes the round-3 repro rc=2. `case $x in a) echo hi;; (b) grep -c x /tmp/y;; esac` (no `.claude`) stays rc=0.

## Action items

- [ ] Next rung owner (`cap-ladder.py`): structural fix in place of the regex. In `_analyse_statements`, before the split, refuse the whole command when it has a `case` word in command position and names `.claude` anywhere. Pin `(b) sh -c 'touch .claude/x'`, `PAT)`, multi-line and one-line forms in `WRITE_CONTROLS_6124`, and keep a `case` with no `.claude` as a pass.
- [ ] If the rung wants the minimum change: the regex `^\(?[^()]*\)` at `claude-path-write-guard.py` (fd4569ba, `_stage` arm check) plus the round-3 repro as a write control. Verified on a copy (see Verification).
- [ ] Mark sp-1312144e fixed when the PR merges (fd4569ba closes it).
- [ ] sp-ae200451 (python heredoc reader) stays out of scope: `strip_heredocs` drops the body before `python_reader_invocation` sees it. That is not a one-line change.
