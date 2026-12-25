# RCA: Temp folders waited on ages and a list of names

**Date:** 2026-12-24
**Trigger:** The 2026-12-24 census for ASK-7562 found 1,248 `tmp.XXXXXX` folders holding 3.9 GB.
**Surface-fix commit:** pending
**Structural-fix commit:** pending

## What happened

Idle shell-test folders were not reclaimed. The 71 without git held 1.09 GB and waited 6 hours under low disk, 7 days in the daily run. Another 596 held git but had names outside `TEST_REPO_SHAPES`, so `tmp-test-repos` kept 1.64 GB. The rule never asked what the repos contained.

The coordinator narrowed the first ASK-7562 no-git rule: without a commit, nothing proves who made such a folder. `tmp-no-git` now takes only an empty folder or a measured shape in `NO_GIT_SHAPES`, and only when it holds no git or secret file. Documents, mail, media, exports and unknown names stay for `tmp-mktemp-shell`, unchanged.

## Surface symptom

- No-git folders: 71, 1.09 GB, idle 3 to 6 hours.
- Folders with git and an unlisted shape: 596, 1.64 GB.
- All 365 folders with git that were inspected had only made-up test addresses in every commit.

## Surface root cause

The ages were too long for folders with nothing to lose, and the gate was a name list. `tmp-test-repos` required a known shape before it read any fact about the repos, so a new shell-test layout was invisible until someone added its names. For no-git folders, no git alone proved only that no repo lived there. It did not prove the contents were disposable.

## Structural root cause

### Root cause #1: the rule listed names instead of asking facts
type: code-defect

`TEST_REPO_SHAPES` is an allowlist of one moment's test layouts. Every new layout is a miss, and the safe default is keep, so the misses accumulate. The commit author and committer already say whether a repo is made up; the gate did not read them.

### Root cause #2: the shell tests leave their working folders
type: process

The folders come from shell tests that do not remove their `mktemp -d` directory, starting with PR 1640. The janitor is the cleanup of last resort, so a test that leaves a folder makes disk use depend on the janitor's rules.

### Root cause #3: a no-git folder has no commit to speak for it
type: code-defect

No commit names the maker of a no-git folder. Its safe allowlist is therefore deliberate, not a snapshot to outgrow: an empty folder, the made-up slide decks (required `base`, `mine`, `check.py`, `make.py`, `made-up.pdf`, `base.txt`, `mine.txt`), or the video checker fixture (its required `main`, `mine`, `frames`, `good`, poster and no-sound outputs). Anything else needs a named shape before it can go.

## Verification

- Ran `python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_disk_janitor_test_repos.py q-system/.q-system/tests/test_disk_janitor_reclaim.py`, got `188 passed, 1 warning, 26 subtests passed in 216.79s`.
- The focused `tmp-no-git` selection passed 21 tests and 4 subtests, and the changed `test_disk_janitor_reclaim.py` selection passed 3 tests.
- The new cases cover both measured shapes, an empty folder, a missing required name, `contract.pdf`, documents, mail, media, unknown scripts, 3.5 h and 2.5 h under low disk, 7 h and 5 h daily, a deep `.git`, a secret, a live process, an unknown shape, author and committer addresses, a reflog-only commit, an empty repo, and a package's `.pem`, which keeps the folder.
- Mutation checks killed three gate changes: required names removed, optional-name rejection removed, and the empty-folder exception removed.

## Contributing factors

- The shape list had no owner for new test layouts, so a new shell test silently added permanent disk use.
- The old gate could not distinguish a made-up repo from real work by name, so it kept both.
- The two temp rules had different daily and low-disk ages, which hid the no-git class from the 6-hour low-disk path.

## Recurrence

- `rca-janitor-lists-what-is-unsafe-2026-12-22.md`: its action replaced the unsafe-to-delete lists of the scratch rules with a proof. The same list shape remained in `tmp-test-repos`, so a name the list did not know still meant keep.

## Fixes shipped

- Surface fix: `tmp-no-git` takes an empty folder or a measured `NO_GIT_SHAPES` layout with no git at any depth and no secret after 6 hours daily or 3 hours under low disk. A document, mail, media, export or unknown name gets `skip-other-shape` and stays. `tmp-mktemp-shell` now also keeps a no-git folder holding one of those file types at any depth as `skip-documents`, listed in `kept_documents`, instead of taking it at 7 days or 6 hours under low disk.
- Structural fix: `tmp-test-repos` passes an unknown shape when every commit in every repo has a test address for both author and committer. A repo with no commit passes only with no remote. An exception for package files by their path was taken out again: a key can be added to such a file, and `test_disk_janitor_packages.py` caught it.
- Codex work folders: `codex-marketplace-work` takes only `marketplace-upgrade-XXXXXX` in `.staging` and `marketplace-backup-XXXXXX` beside it after 6 hours daily or 3 hours under low disk, aged by the newest write inside and guarded by the open-files check.
- Review fault 1: the three new rules aged by `newest_written` alone, so a rename with old file times looked old at once. Their clock is now the later of `newest_written` and the folder's own ctime, and the tests move `JANITOR_NOW` instead of trying to set ctime.
- Review fault 2: `lsof +D` failures and warnings read as no open files. Only exit 0 or 1 with empty stderr is an answer; anything else keeps the folder with the lsof reason. `-w` was tried and taken out: it hid that lsof could not open a folder (second review).
- Review fault 3: the test-address list missed addresses the shell tests commit with. The exact list now covers the made-up addresses found in q-system, plugins and automation, with `t@t.co` excluded on purpose, and a source scan fails on a new one.

## Action items

- [ ] Land the ASK-7562 change with the test file and the reclaim expectations. Owner: janitor maintainers. Type: code
- [ ] Make the shell tests remove their `mktemp -d` folder on exit and on a trapped signal. Owner: test infrastructure. Type: test
- [ ] Re-measure the `tmp.XXXXXX` count and bytes one week after the change. Owner: janitor maintainers. Type: process

## Lessons

- Repo facts beat a name list. A no-git folder has no such facts, so its allowlist is deliberate and stays narrow.
- A test that creates a temp folder owns its removal; the janitor is not a substitute.
- An age gate can be short only when the folder is empty or fits a measured shape, and holds no repo or secret.