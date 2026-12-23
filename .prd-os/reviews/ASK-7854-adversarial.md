Verdict: approve
a1ad5e9b0f7e94b8a1a120cafe144d1e5e861a67

No blocker and no major. Six minors, all reproduced. Findings 1 and 3 are the two worth fixing before merge: each is a small change, and each makes a red that is not the PR author's fault.

## What I checked

Scripts and small repos are in `/private/tmp/claude-501/s/356927675798/scratchpad/sana-7854/adv.IN71`. The tree was not edited.

- **New tests, this branch:** `pytest test_pipefail_grep_lint.py` gives 25 passed with Homebrew bash 5.3 first on PATH, and 25 passed with /bin/bash 3.2 first.
- **New tests, without the fix:** with `PIPEFAIL_REPRO_ROOT` on the two origin/main files, 2 failed and 23 passed, 3 runs out of 3. The reproducers are red every time.
- **Worker test:** `test-worker-starts-review.sh` gives 15 pass here. With origin/main's linear-worker.sh it gives 2 FAIL, 3 runs out of 3.
- **Small-input meaning:** I read every production rewrite. I looked for the one known difference (`printf '%s' ""` feeds no line, `<<<""` feeds one empty line) in rewritten lines whose pattern is a variable. No caller passes an empty pattern.
- **Shell versions:** `bash -n` on every changed shell file with 3.2 and 5.3 is clean. No rewritten file runs under plain `sh`.
- **Tests that cut scripts by exact text:** I searched every tracked file for the first 45 characters of the removed pipes. The only two old-text hits are frozen fixtures. The mutant in test-updater-arms-new-jobs.py matches the new line. No test was left cutting text that is gone.
- **Other scanners:** I grepped the lint, guard, gate and check scripts for patterns that key on the old pipe shape. None do.
- **verify.yml step:** a missing base ref exits 2, `HEAD^` is the fallback, and the checkout is full depth. I found no path where the step passes without scanning.
- **Lint against the repo:** compared with a looser scan. No direct one-line `echo/printf | grep -q` in a pipefail file is missed today.
- **Here-string with an unwritable or missing TMPDIR:** bash 3.2 falls back and still finds the match.

## Findings

### 1. minor: .github/workflows/verify.yml:159, pipefail-grep-lint.py `--base`: an unrelated PR goes red after main shrinks the baseline

The lint compares the checkout with the tip of `origin/main`, not with the merge base. A PR's merge ref is fixed when its event fires, and `origin/main` is fetched when the job runs. A re-run, or a merge to main in between, makes the old lines look new. `verify` is a required check and branch protection is not strict (`strict: false`), so nothing refreshes the PR first. The planned second PR on this ticket shrinks the baseline, so it creates this state.

Repro (`mb.py`; the PR only edits a readme):

    merge ref, main as it was:    rc 0  ok, no new line (1 baselined)
    same merge ref, main shrank:  rc 1  a.sh: the baseline grew (it may only shrink)
                                        a.sh: new since main, the baseline does not cover it
    merge base:                   rc 0  ok

Fix: pass `git merge-base "$base" HEAD`. The blocked-paths step in the same file already diffs from the merge base.

### 2. minor: pipefail-grep-lint.py `main()`: a racy line already on main is charged to every PR

The lint fails on the whole tree, even with `--base`. Open PR #1508 adds two such lines in test-worker-dispute.sh, and its `verify` is green because it ran before this lint existed. If #1508 lands first and this PR merges on its existing green, or the reverse without a new run, main is red and so is every later PR.

Repro: this branch plus #1508's copy of that file, then a commit that only edits README.md, linted with `--base HEAD^`:

    test-worker-dispute.sh: && printf '%s\n' "$REV" | grep -q 'REVIEW_RC=0' && ...
    test-worker-dispute.sh: && printf '%s\n' "$REV" | grep -q '\$REVIEWER_CMD "\$PR_NUM"' \
    rc=1

#1508 is still failing kipi/reviewer-approved, so it will probably get another push, which lowers the risk. At the least, re-run `verify` on whichever of the two merges second.

### 3. minor: q-system/.q-system/tests/test_pipefail_grep_lint.py: fails in instance repos

`q-system/` syncs to every instance. This test reads `kipi-update.sh`, which instances do not have, and lints the instance's own scripts. It is in `expected_tests` but not in `capability/skeleton_only`, the set the gate skips in instance mode.

Repro: `q-system/` from this branch plus one instance script holding the old form, then `capability-gate.py --repo-root . --only <this test>`:

    capability-gate mode=instance
    RED: test-failed rc=1: q-system/.q-system/tests/test_pipefail_grep_lint.py
    FAILED ::test_updater_leak_verdict_check_does_not_false_abort
    FAILED ::test_this_repo_has_no_line_outside_the_baseline

Consulting has five scripts of its own that would trip the second one, for example `automation/clean_disk.sh`.

Limit: the sync runs the gate with `--check-only`, so a sync does not go red. The red shows in the full per-instance run (`fleet-capability-verify.py`). At least three older tests have the same gap. The fix is one JSON file in `skeleton_only`, a path that is not in allowed.json today.

### 4. minor: pipefail-grep-lint.py: new racy lines the lint lets in

The spec says the lint "refuses a new such line". Each of these exits 0 with "ok, no new line" (`cases.py`, `mb.py`, `libs.py`):

- **Library sourced through `$(...)`:** `. "$(dirname "$0")/lib.sh"` and `source "$(cd "$(dirname "$0")" && pwd)/lib.sh"`. `SOURCE_CMD` stops at the first space, so the library is not covered. The repo uses this form in open-loops-heartbeat.sh:50 and pr-verdict-lib.sh:23. Both of those libraries are covered today by another route, so the gap is for a new one.
- **`if ! . "$D/lib.sh"`**, and `. "$D/$LIB"`.
- **A digit in the flag group:** `grep -qm1 x`.
- **pipefail not at the start of a line:** `[ -n "$B" ] && set -o pipefail`, `if ...; then set -o pipefail; fi`, `#!/bin/bash -o pipefail`.
- **One byte that is not UTF-8:** `shell_files()` skips the whole file without a word. A copy of friction-note.sh with a Latin-1 comment and a racy line passes, and `bash -n` accepts it. This is the gate failing open on a file it cannot read. No tracked `.sh` file is in that state today.
- **Grouped writer or a text that spans lines:** `{ echo a; echo "$X"; } | grep -q x`, `echo "a<newline>$X" | grep -q x`. The second is stated in a code comment.
- **Baseline deleted, then re-created:** once the file is gone at the base, the growth check is skipped, so a PR can add a racy line together with a new baseline. Repro: `new racy line + re-created baseline: rc 0`.

The reverse also happens. A trailing comment, heredoc text or a message string that quotes the pattern is refused, for example `x=1  # never echo "$X" | grep -q y`.

The first, third and fifth are the ones I would fix: parse `$(...)` in the source target, allow digits in the `-q` group, and fail on an undecodable `.sh` file.

### 5. minor: q-system/.q-system/scripts/linear-worker.sh:2948: a full disk now reads as "no review running"

The comment above the line says an unreadable process table counts as live, "the side that starts nothing". The here-string needs a temp file for a large table (`ps -axo command` is 287,301 bytes on this machine). When bash cannot write that file, the redirect fails with status 1, the same as "no match", so the worker goes on to start a second review.

Repro with `ulimit -f 1` standing in for a full disk, a 200 KB table that does name the review, on bash 3.2 and 5.3:

    cannot create temp file for here document: No space left on device
    NOT live, second review starts

`[ "$(printf '%s\n' "$table" | grep -Ec PATTERN)" != 0 ]` reads all input and needs no temp file. On the same input `grep -c` found the review. The old pipe also missed a table this size, so this is not worse than main in practice. It does not meet the stated rule.

I looked at the other production here-strings for the same failure. The leak-gate checks abort when the first here-string fails, which is the safe side. I did not reproduce a wrong pass in the others.

### 6. minor, pre-existing: q-system/.q-system/scripts/pr-verdict-lib.sh:394: the same race remains where a miss means approval

`printf '%s' "$block" | _blocking_majors | grep -q .` sits between two lines this PR rewrote in the same function. When the majors fill more than one awk write, awk gets SIGPIPE, the test reads false, and the verdict falls through to the next branch. The lint does not see it, because the command before grep is not echo or printf.

Repro, calling `verdict_from_findings` under `set -uo pipefail`:

    3.2.57  majors=50  bytes=14855  approved-by-mistake=0/40
    3.2.57  majors=60  bytes=17825  approved-by-mistake=34/40
    3.2.57  majors=70  bytes=20795  approved-by-mistake=40/40
    5.3.20  majors=60  bytes=17825  approved-by-mistake=35/40

The wrong answer is `APPROVE WITH NITS`. It is not reachable on real data so far: across 3,453 stored reviews with majors, the largest has 4,809 bytes of them, and it breaks from about 16,000. That is why this is a minor. `[ -n "$(printf '%s' "$block" | _blocking_majors)" ]` closes it.

## Why approve

Main has every one of these races today and no lint. No rewrite I checked gives a different answer on small input, and the new tests are red without the fix. The false reds in 1 to 3 can be recovered by updating a branch or adding one file, and the gaps in 4 leave the repo no worse than it is now.
