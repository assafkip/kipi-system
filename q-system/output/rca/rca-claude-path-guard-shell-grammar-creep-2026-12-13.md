# RCA: PR #1148 (ASK-6124) reached the 3-round review cap; each round found a new shell-grammar shape in code the PR itself added

**Date:** 2026-12-13
**Trigger:** round-3 review of PR #1148 at head 031387fd, verdict REQUEST CHANGES. Reviews: `~/.config/kipi/pr-reviews/assafkip_kipi-system__pr-1148-20261213-{084112,085919,090919}.md`
**Surface-fix commit:** none yet. Round 4 is not started (fleet cap). Next actor: `cap-ladder.py` (com.kipi.cap-ladder, kickstarted by pr-review-agent.sh at 17:14Z).
**Structural-fix commit:** none yet (see action items).

## What happened

ASK-6124: `claude-path-write-guard.py` refused read-only commands over `.claude`. The founder could not have agents look at tickets. Probing origin/main found four refusing shapes:
- git global options (`-C`, `-c`, `--no-pager`) hid the subcommand: "git ? targets .claude/".
- any `python3 -c` naming a `.claude` path: "pipeline feeds".
- loop keywords (`until`, `for`, `do`, `if`) became the program.
- `python3 script.py <.claude glob>`: "re-enters the shell".

Round 1 fixed those and closed four git write holes. Each review round then found a gap in the shell keyword handling the PR added:
- Round 1: `open(*[p,'w'])` skipped the AST mode check (major). `done`/`fi`/`esac` not stripped (major). `gh -R` value read as subcommand. `for` bound to the first `.claude` mention.
- Round 2: approve with one minor. Stripping output redirects let `done >& .claude/x` pass. A `.claude` case pattern hid the arm's write.
- Round 3: my round-2 fix (`break` on a case header) re-blocked a multi-line `case "$f" in` loop (major). The case-arm reader gate checks only the arm's first stage, so `.claude/*) cat $x && touch $x` passes (minor).

## Surface symptom

Round 3, finding 1, as the reviewer measured it:

```
for f in .claude/transcripts/*.jsonl; do
  case "$f" in
    *.jsonl) wc -l "$f";;
  esac
done
HEAD 031387fd rc=2 'case' would write inside .claude/
prev 778d42d3 rc=0
```

## Surface root cause

`_strip_keywords` (`claude-path-write-guard.py` near line 1099): a `case` header with no `)` token now `break`s. The splitter cuts on `\n`, so a multi-line header arrives alone and `case` becomes the program. Finding 2: the case-arm gate in `_stage` checks `rest[0]` only; `&&` and `;` put the arm's later commands in separate statements where `$x` is unbound.

## Structural root cause

### Root cause #1: `case` support was scope creep, and each patch to it opened the next gap

type: process

ASK-6124's acceptance names `ls`, `for`-in and script argv. `case` was not needed. I added it in round 2 because round 1 listed `case ... esac` beside the `done < file` idiom. `case` binds a word to a pattern, and the arm acts on that word, which this parser cannot bind. That makes `case` a new class, not a keyword to strip. Round 2 patched one arm shape, round 3 found two more. This is the "N patches = a single authority" pattern: the guard has no shell grammar, so each grammar feature becomes a list of special cases.

### Root cause #2: the round-2 fix was verified against the reviewer's shapes only

type: process

The round-2 tests pinned the exact shapes the reviewer named. No multi-line variant was probed, though `STATEMENT_OPS` splits on `\n` and a multi-line `case` is the common form. The negative-control habit held for writes, not for reads.

## Contributing factors

- The guard is a token-and-statement walker with no shell grammar. Any compound command (`case`, `for`, `while`) is cut into fragments before it is judged.
- `STATEMENT_OPS` includes `\n`, so a construct's multi-line and one-line forms take different code paths.
- The reviewer reports only shapes it ran. A test pinned to those shapes cannot catch the sibling shape.

## Fixes shipped

- Round 1 (826da0fc): git global-option parsing, `python_is_reader` AST allowlist, keyword stripping, `for` binding, four git write holes closed.
- Round 2 (778d42d3): starred `open()` refused, `done`/`fi`/`esac` stripped, `gh -R` parsed, `for` binds a guarded word.
- Round 3 (031387fd): only input redirects stripped, case-arm reader gate. This commit carries the round-3 major.

## Lessons

- In a gate with no grammar, add a construct only when the ticket names it. Each construct is a new class, not a keyword.
- Before pushing a review fix, probe the multi-line and compound siblings of every shape the reviewer named, not only the named shape.

## Verification

- Round 3 review reproduced both findings against 031387fd and found the prior head 778d42d3 rc=0 on finding 1.
- Everything else in the PR held across three rounds: pytest 14 passed, `test-claude-write-path.sh` 155/0, `probe_guard.py` 27/27, `test_hook_fail_closed_population.py` 115, and 23 python/git bypass shapes refused.

## Action items

- [ ] Round 4 owner (`cap-ladder.py` rung 1): remove ALL `case` handling from `_strip_keywords` and the case-arm gate in `_stage`. `case` then behaves as on origin/main (refused when it names `.claude`). Drop the `case` entries from `READ_SHAPES_6124` and keep the `case` entries in `WRITE_CONTROLS_6124`. This closes round-3 findings 1 and 2 by subtraction.
- [ ] Same commit: add a multi-line `for ... do\n ... \ndone` read shape and a multi-line write control to the test, since `\n` is a statement boundary.
- [ ] File a separate ticket for `case` reads over `.claude` only if a live refusal is recorded. Do not re-add it inside ASK-6124.
- [ ] Spillover already filed: sp-ae200451 (python heredoc reader `python3 - "$f" <<PY`), sp-e66a5d35 (rule-gate TAMPER alarm on every tool call).
