# RCA: PR #1138 (ASK-7014 client-name-pretool) reached the 3-round review cap

**Date:** 2026-12-13
**Trigger:** PR #1138 round 3 at head 9926e699 returned REQUEST CHANGES (one major, one minor). The cap is 3 rounds, so there is no round 4.
**Next actor:** Sana, via linear-worker on ASK-7014. The redesign below is specified. cap-ladder.py owns the capped PR #1138 itself.

## Summary

- Round 1: REQUEST CHANGES. Majors: the proposal's `requires: null` was refused by apply_claude_changes.py. Any unreadable `-F` blocked the call, including an unrelated `grep -F` in the same compound. Minors: a relative body path ignored `cd`, and `-F -` stdin was skipped.
- Round 2: REQUEST CHANGES. Major: shlex treats a newline as whitespace, so a `cd` line and the `gh` line merged into one segment. Minor: `cd "$VAR"` was joined literally.
- Round 3: REQUEST CHANGES. Major: a backslash line continuation or a trailing `#` comment split or merged segments, so a client-named body file passed with exit 0. Minor: a `cd` inside `( )` leaked past the closing paren.

## What happened

PR #1138 added a PreToolUse hook that refuses `gh pr` text naming a client. The hook has to find the body file that gh will read. Three review rounds each found a shell construct where the hook found the wrong file, or none.

## Surface symptom

Each round found a new shell construct that the hook's segment parser read differently from bash.

## Surface root cause

`body_sources()` rebuilds bash's command structure (separators, `cd` state, subshells, stdin redirects) with shlex. shlex is not a bash parser.

## Structural root cause

The design asked the hook to know exactly which file gh will read. That needs a full shell evaluator, and every partial evaluator has an unbounded tail of constructs it gets wrong. Rounds 2 and 3 each fixed the previous round's construct and exposed the next one. This is the same failure three times, and a third patch would be a guess. The precision target was wrong, not the patch.

type: code-defect

## Verification

- The round-3 head runs 24 of 24 hook cases green. Against round 2, 3 cases fail.
- The proposal applied to a scratch copy of the user settings: "OK applied client-name-pretool-user: 1 edit(s), 1 file(s), hooks 40->41, gates held".
- The round-3 major is not fixed on this branch. Per the cap rule, no fix was pushed after round 3.

## Contributing factors

- The first version chose "block when a body file cannot be read" before measuring how often agents use variables and compounds.
- Each round's fix was tested only on the construct the reviewer named, not on the class.

## Fixes shipped

- Rounds 1 and 2 fixes are on the branch: segment-scoped flags, `cd` tracking, `-F -` sources, newline separators, expansions skipped with a note.

## Action items

- [ ] Sana (ASK-7014): replace segment parsing with a parse-free rule. Scan the whole command text. Collect every token that follows `-F` or `--body-file`, plus every `<` target and `cat` argument, anywhere in the command. Try each against the session cwd and every `cd` target in the command. Read whatever resolves, skip what does not, and never block on an unreadable path. Over-reading a file costs at most a false block, which the trailer clears. Under-reading is what leaks. Test it on a construct table (continuation, comment, subshell, newline, variable, heredoc), not on single cases.
- [ ] Sana (ASK-7016): the Linear-comment branch (local branch sana/ask-7016, commits 4ddb2aea and bcae9100) has no shell parsing and is unaffected. Cherry-pick it onto main once the ASK-7014 hook lands.
- [ ] cap-ladder.py: owns PR #1138 (capped).

## Lessons

When a reviewer finds a new instance of the same class twice, change the design so the class cannot matter. A hook that must guess shell semantics should over-read and never block on what it cannot resolve.
