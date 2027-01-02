Verdict: approve
Commit: a1ad5e9b0f7e94b8a1a120cafe144d1e5e861a67

No blocker and no major. Three minors and one nit, none of which breaks what this PR ships to main.

## What I checked

1. Every rewrite keeps its meaning.
   - My own pairing script (not pairs.py) rebuilt each old line from its new one: `words 484 odd 5`. I read the 5. Four are correct rewrites my normaliser did not know (`kipi-update.sh` plugin exclude, `linear-worker.sh` disk-floor, `test-receipt-carry-approval.sh`, `test-repo-preflight.sh` line 289). The fifth is the new test case 3e.
   - Read all production diffs by eye: negation, `&&`/`||` chains and exit status as a function's last command are unchanged.
   - Flags: no rewritten grep uses -v, -c, -z, -o or -L. The only -c on a rewritten line belongs to a separate `grep -c` that was not touched.
   - `printf '%s'` against the here-string newline: ran 184 of those greps against one empty line. No literal pattern matches it. The ones that did have a variable pattern, empty only in my harness. `portability-lint.sh` `$ok` is guarded by `[ -n "$ok" ]`.
   - Shells: all 94 files are bash. The generated stubs holding `<<<"$*"` have `#!/usr/bin/env bash`. No rewritten line sits in an sh stub or an ssh command.
   - /bin/bash 3.2.57 and bash 5.3.20: nested `"${x#"$y/"}"`, `<<<"$(tail ... "+${F:-1}" ...)"`, eval strings, a loop reading stdin, and raw bytes (\001, \177, backslashes, quotes) all behave the same. `/bin/bash -n` is clean on every changed shell file.
   - Leftover anchors: `git grep` for the old text of each changed production line finds only frozen fixtures and `kipi-update.sh.bak-test`. The one mutant that needed the new text (`test-updater-arms-new-jobs.py`) has it.
2. The lint.
   - 31 lines baselined, rc=0. A separate coarse detector over 378 shell files found no echo/printf piped directly into `grep -q` that the lint does not know.
   - 32 extra racy forms: 28 refused. Missed: a writer argument with a real newline in it (documented in the code), `env LC_ALL=C grep`, `"$GREP"`, a comment between pipe and grep. None of these exists in the repo today. It also does not see pipefail set as `cd x && set -o pipefail`, inside `( ... )` or a one-line function, or in the shebang; no racy line is hidden by that today.
   - 12 extra safe forms: 2 wrongly refused (a quoted message `fail "echo x | grep -q y"`, a trailing comment). Both fail closed.
3. The verify.yml step.
   - Checkout has `fetch-depth: 0`, so `origin/main` exists on a PR. Lint against `origin/main`, the main sha and `HEAD^`: rc=0 for all three.
   - An all-zero or empty "before" sha makes `git cat-file -e` exit 128, so the `HEAD^` fallback is taken. An unresolvable base exits 2.
   - I ran the lint with each base. I did not run the workflow itself.
4. The new tests fail without the fix.
   - `test_pipefail_grep_lint.py` with PIPEFAIL_REPRO_ROOT on main's files: `2 failed, 23 passed` (both reproducers). On the branch: `25 passed`.
   - `test-worker-starts-review.sh` with KIPI_WORKER_UNDER_TEST on main's worker: `PASS: 11  FAIL: 4`. On the branch: `PASS: 15  FAIL: 0`. Same result under bash 5.3 and /bin/bash 3.2.

## Findings

### 1. minor: q-system/.q-system/scripts/pr-verdict-lib.sh:394. The same race is left in the verdict gate, and it fails open

`verdict_from_findings` had its other three greps rewritten. This one stays:

    elif printf '%s' "$block" | _blocking_majors | grep -q .; then printf 'REQUEST CHANGES'

awk writes in blocks. Once the blocking majors need more than one block, `grep -q .` exits on the first, awk takes SIGPIPE, and the function answers APPROVE WITH NITS.

Command: source the lib under `set -o pipefail`, write a FINDINGS block of N `major|` rows (about 115 bytes each), call the function 200 times.

    majors=120   200 REQUEST CHANGES
    majors=150   158 APPROVE WITH NITS;  42 REQUEST CHANGES
    majors=2000  200 APPROVE WITH NITS

Minor because it was there before this PR, no real review has 150 majors, and the PR body lists this class as not covered. It is in an allowed file. Fix: `elif [ -n "$(printf '%s\n' "$block" | _blocking_majors)" ]; then`.

### 2. minor: q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_pipefail_grep_lint.py.json. The new test ships to instances, where it cannot pass

The test file syncs to every instance. It reads `ROOT/kipi-update.sh`, which none of the 13 registered instances on this machine has. It also lints the whole repo against a baseline the skeleton owns, and 4 of the 13 have racy lines in their own scripts. It has no `skeleton_only` entry, so the full gate (`kipi check` in an instance) runs it.

Command: `git archive HEAD q-system` into a fresh repo with no registry, then `capability-gate.py --repo-root . --only q-system/.q-system/tests/test_pipefail_grep_lint.py`.

    capability-gate mode=instance
    RED: test-failed rc=1: q-system/.q-system/tests/test_pipefail_grep_lint.py
    FileNotFoundError: ... inst/kipi-update.sh

A neighbour that is declared (`test_claude_md_commands_resolve.py`) gives `ran=0 skipped-skeleton-only=1`.

Minor because the post-sync gate uses `--check-only` and runs no tests, and other synced tests already fail the same way (for example `test_promotion_receipt.py`, 68 failed in the same fixture). Fix: add the `skeleton_only` entry. That path is not in allowed.json, so the spec would need it.

### 3. minor: .github/workflows/verify.yml:159. Re-running an older PR run goes red once main shrinks the baseline

The step compares the checked-out merge commit with the tip of `origin/main` at run time. A re-run keeps the old merge commit. If main has shrunk the baseline since, the old baseline reads as grown. The next PR on this ticket plans to remove 14 entries, so this will come up.

Command: a small repo where main fixes a line and shrinks the baseline after the PR branch was cut, and the PR touches no shell file.

    --base main                          rc=1  a.sh: the baseline grew (it may only shrink)
                                               a.sh: new since main, the baseline does not cover it
    --base "$(git merge-base main HEAD)" rc=0  ok, no new line (1 baselined)

It fails closed, and a new push to the PR clears it. Fix: `base="$(git merge-base "origin/$BASE_REF" HEAD)"`. On a current merge commit that is the same commit as today.

### 4. nit: q-system/.q-system/scripts/pipefail-grep-lint.py:31. A library sourced as `. "$(dirname "$0")/lib.sh"` is not followed

SOURCE_CMD stops at the first space, so the target is read as `"$(dirname`. A lib with `echo "$1" | grep -q x`, sourced that way from a pipefail script, gives `ok, no new line`, rc=0. `open-loops-heartbeat.sh:50` uses this form, but its library is also reached by a plain path. No racy line is hidden by it today.

## Limits

- Not run: the full suite, the workflow on GitHub, and unchanged tests that call changed scripts.
- My experiment folders are `rv.f34w` and one other `rv.*` folder beside this file. The worktree was not changed.
