# RCA: PR #953 got a major in each of 3 review rounds, all "a test goes red inside a fleet job"

**Date:** 2026-11-30
**Trigger:** pr-review-agent.sh round 3 on PR #953 (ASK-6020) hit the 3-round cap; its "On the review process" section named one root cause behind all three majors.
**Surface-fix commit:** pending
**Structural-fix commit:** pending

## What happened

PR #953 cuts four context injectors (voice-dna-loader, lessons-inject, knowledge-inject, open-loops) for fleet jobs. The cut reads the run type from the ambient env: `CLAUDE_CODE_ENTRYPOINT=sdk-*` AND `KIPI_AGENT` set. Every test process a fleet job spawns inherits that env, so owning tests that fire a cut hook, or call `should_inject` in-process, got 0 bytes and went red inside a worker or the reviewer, while CI (no fleet env) stayed green. Each round fixed the files the review named and the next round found another one.

## Surface symptom

Round 3, the declared floor command for `test_turn_classifier.py`, run in the reviewer's own fleet job:

```
$ cd q-system/.q-system/scripts && python3 test_turn_classifier.py
FAIL: test_injects (__main__.TestClassifier.test_injects) (p='write the post')
Ran 24 tests in 1.291s
FAILED (failures=17)
```

Round 1: same file plus `test/test-open-loops.sh` red. Round 2: `test/test_voice_dna_loader_is_advisory.py` red (2 of 7).

## Surface root cause

Round 3's delta (`ef2bc722`) deleted the module-level `setUpModule` scrub in `test_turn_classifier.py` and moved the scrub into an autouse fixture in `scripts/conftest.py`. The fragment `capability/expected_tests/q-system__.q-system__scripts__test_turn_classifier.py.json` declares `"runner": "python3"`, so `capability-gate.py:908` runs `python3 test_turn_classifier.py`, which ends in `unittest.main()` and never loads `conftest.py`. The fixture never ran; 17 subtests saw the fleet cut.

## Structural root cause

### Root cause #1: the runner that decides whether a scrub runs was never consulted
type: implicit-contract

Whether a test-side env scrub executes depends on the runner: a conftest fixture runs only under pytest; a `setUpModule` runs under unittest and pytest; an import-time statement runs under all three. The runner is declared in one place, the `runner` field of `capability/expected_tests/*.json`. No round looked there. Round 1 and round 2 findings were filed against symptom files (`turn_classifier.py:190`, `test_voice_dna_loader_is_advisory.py:23`), so each fix was "fix the named files", then "fix all files at once with conftest", which assumed pytest for a file declared `python3`.

### Root cause #2: CI cannot see this failure class
type: missing-test

GitHub Actions has no `KIPI_AGENT` and runs as `CLAUDE_CODE_ENTRYPOINT` unset, so every owning test is green in CI by construction. The only environment that exposes the leak is a fleet job, and the only fleet job that ran the owning tests was the reviewer. Nothing in the declared floor ran an owning test under fleet env. The detector was a reviewer's shell, one round at a time.

### Root cause #3: each round verified with an instrument different from the gate's
type: process

- Round 1 fix: verified with `python3 -m pytest test_turn_classifier.py ...`. The scrub was in `setUpModule`, which happened to run under both runners. Missed `test_voice_dna_loader_is_advisory.py`, because the sweep covered files the review named, not the set of tests that reach a cut hook.
- Round 2 fix: verified with `python3 -m pytest` on the owning files under fleet env. Green, because the new conftest fixture runs under pytest. The declared runner for `test_turn_classifier.py` is `python3`, which was never run.
- No round enumerated the owning tests from the manifest or ran the gate's exact command line.

## Verification

Before the fix, ran every owning test with its declared runner (gate shape: cwd=root, QROOT, KIPI_TEST=1), fleet env set (`KIPI_AGENT=pr-reviewer CLAUDE_CODE_ENTRYPOINT=sdk-cli`) and unset, at `ef2bc722`. Got 23 of 24 runs OK, one red, matching round 3:

```
fleet  rc=1 python3  test_turn_classifier.py   Ran 24 tests  FAILED (failures=17)
unset  rc=0 python3  test_turn_classifier.py   Ran 24 tests  OK
```

After the fix: see below.

## Contributing factors

- The env var names lived in four places (run_type.py, conftest.py, test-open-loops.sh, test_run_type helpers), so "scrub the fleet env" had no single owner to grep for.
- `test_run_type.py` passed explicit env dicts everywhere, so the suite that owns the cut was green in every env and gave false comfort that the cut was test-safe.
- Review findings pointed at the file where the symptom showed, not at the contract (declared runner) that decides the fix's reach.

## Fixes shipped

- Surface fix: `test_turn_classifier.py` scrubs the fleet env at import, before `turn_classifier` is imported, so it holds under python3, pytest, and a direct run. Commit pending.
- Structural fix: `test_run_type.py::TestOwningTestsHoldInAFleetJob` discovers every manifest fragment whose test file reaches a cut hook, runs each with its DECLARED runner (the gate's command shape) under fleet env, and fails on any red. CI now sees the class with no fleet env of its own. `run_type.FLEET_ENV` is the one list of names. Commit pending.

## Recurrence

<!-- rca-recurrence-skip -->

## Action items

- [ ] Import-time fleet-env scrub in test_turn_classifier.py — owner: sana (ASK-6020) — type: test
- [ ] Declared meta-test that runs every owning test's declared runner under fleet env — owner: sana (ASK-6020) — type: test
- [ ] `run_type.FLEET_ENV` as the single list of scrubbed names, read by conftest.py and the meta-test — owner: sana (ASK-6020) — type: code
- [ ] Kill mutants: scrub removed, meta-test discovery emptied — owner: sana (ASK-6020) — type: test
- [ ] Round 4 review of the pushed head — owner: pr-review-agent.sh (fresh reviewer after cap release) — type: process

## Lessons

- A test-side env fix is only as wide as the runner that loads it. Read the `runner` field in `capability/expected_tests/` before choosing setUpModule, conftest, or import time.
- Verify with the gate's own command line, not with the runner you happen to prefer.
- When a fix reads ambient env, CI is structurally blind to it. Put the env into a declared test, or CI will stay green while every agent sees red.
- When the same class comes back a second time, enumerate the population from the manifest; do not sweep the files a review named.
