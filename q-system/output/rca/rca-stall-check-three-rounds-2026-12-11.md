# RCA: PR #1091 (ASK-3816) used all 3 review rounds, and validate went red on a plist the local checks never parsed
**Date:** 2026-12-11
**Trigger:** PR #1091 reached review round 3. Round 1 was REQUEST CHANGES (4 majors, 1 minor). After the round-2 approval, CI validate went red on `test_linear_alert_triage.py`. Reviews: `~/.config/kipi/pr-reviews/assafkip_kipi-system__pr-1091-20261211-{095550,102446,111909}.md`
**Surface-fix commit:** 6ebbca77 (plist comments, rename to triage-liveness), squashed into a43abadd
**Structural-fix commit:** adb8bf94 (consumer order through hold-label-consumers.json, exit contract), squashed into a43abadd

## What happened

PR #1091 added `stall-check.py` and `alert-triage-liveness.py` with two pinned launchd templates. The first push had 16 green tests, 4 mutants caught, and a GREEN capability gate in check-only mode. Round 1 found 4 majors:
- the job exited 1 on a successful `--apply`;
- `ticket_consumer` ignored `hold-label-consumers.json`;
- the filed line's dedupe identity changed with the item count;
- the stale window let a skipped night read as alive.

All 4 were fixed in round 2 (APPROVE WITH NITS). After that, validate failed: both plist comments contained `--pinned`, which is not well-formed XML. `test_linear_alert_triage.py` globs every template whose command names `alert-triage`, so it parsed the new one. The fix (6ebbca77) took round 3, which approved. The PR merged at a43abadd.

## Surface symptom

Three review rounds, and one CI red on a required check, for a 2-script change.

## Surface root cause

- Round 1: the first cut wrote its own consumer map and exit contract. It did not ask the fleet's existing readers (`stall-sweep.py`, `launchd-health-check.py`).
- Validate: a double dash inside an XML comment. `plutil -lint` did not reject it, and no local test parsed the new template with Python's expat.

## Structural root cause

### Root cause #1: the sibling script's decisions were read for shape, not for its scars
type: implicit-contract

`stall-sweep.py` already resolves consumers through `hold-label-consumers.json` in reader order (PR #689), and exits 0 under `--apply` when it hands every gap. I read its header for its population, not for those two rulings. So round 1 re-found two lessons that already live in that file.

### Root cause #2: covering tests were picked by name, not by what reads the changed files
type: process

The plist-reading tests were chosen by name (`test-job-checkouts.py`, `test-install-*`). A grep for readers of `com.kipi.*.plist` names 10 tests, `test_linear_alert_triage.py` among them, and its glob matched the new label. The memory note "Covering tests are found by grep" covered this, and it was not applied.

## Verification

- `python3 -m pytest q-system/.q-system/tests/test_stall_check.py q-system/.q-system/scripts/test/test_linear_alert_triage.py`: 184 passed at 6ebbca77.
- `test_template_is_well_formed_xml` parses both templates with `plistlib`. Negative control, run 2026-12-11: `--pinned` restored in the stall-check template's comment makes plistlib raise "ExpatError not well-formed (invalid token): line 5, column 54". CI showed the same error at line 5, column 64 on the longer liveness label.
- 12 mutants across rounds 1 to 3, each caught by at least one test.
- Live: `launchctl list` shows `com.kipi.stall-check` and `com.kipi.triage-liveness` with last exit 0, both run from pinned trees at a43abadd.

## Contributing factors

- The commit door's full-suite fallback (fixture names not spelled in any test) cost 12 minutes and hid which tests mattered.
- The machine was loaded (3 other agents' pre-commit suites), so a 200s test timed out and looked like a real failure.

## Fixes shipped

- Consumers resolve icebox, then alert, then `hold-label-consumers.json`, then the worker (adb8bf94).
- `--apply` exits 0 when every line is filed, 9 when one is not (adb8bf94).
- Plist comments carry no `--`, the liveness job is renamed so the alert lane keeps its single template, and both templates are parsed in a test (6ebbca77).
- Fixture names are spelled in the test, so `verify_select.py` picks the narrow set.

## Action items

- [x] Pin both templates as well-formed XML in `test_stall_check.py` (owner: sana, done 6ebbca77)
- [x] Memory note: fixture names drive verify_select, and `*.jsonl` is gitignored (owner: sana, done 2026-12-11)
- [ ] Lane-marker gap: stall-check does not read `lane_marker`, and interactive starts write none (owner: sana, ASK-6889, sp-12faa257)
- [ ] Fleet key pause has no consumer; it idles alert triage, dispatch and the DoR drafter (owner: sana, ASK-6870)

## Lessons

- Before writing a new watcher, read the sibling watcher's review scars, not just its header.
- Covering tests for a template are the tests that glob templates. Grep for the reader, not for the file's name.
