## Earlier findings

`comments.txt` was not included in the supplied material, so I could not enumerate the earlier findings independently. The two earlier-round issues identifiable from the delta are settled by the head code:

- **FIXED — held notices and lesson titles must not disappear with the per-instance alerts.** `lessons-daily.sh:581-584` still adds titles, the held-for-review notice and validator refusals to the summary. `lessons-daily.sh:609-615` makes publication, holds, failed persistence/publication, distillation failures, refusals and an off-main skeleton count as `OWN_NEWS`, so those summaries are still sent.
- **FIXED — a fan-out-only summary must not become a second alert shape beside the instance alert.** At `lessons-daily.sh:615-617`, a nonempty `PROP_ALERTS` with no `OWN_NEWS` logs the summary instead of calling `notify`; the per-instance notification loop is unchanged. The new regression case intended to cover this has the setup problem below.
- Earlier minors could not be checked individually because their text was not supplied.

No commands, tests, caller greps or file-existence checks could be run in this no-tool review.

## New finding

**major — the new fanout-only publish case references a fixture that the PR does not contain, so its regression test cannot set up the scenario on the supplied PR contents.**  
`q-system/.q-system/scripts/test/test-lessons-daily-publish.sh:585`

Case 17 copies `fanout-failure-2026-12-21.log`, but the supplied PR file inventory contains only the dated fixtures for 12-18, 12-19 and 12-20. The delta itself changes only three files and adds no fixture. Consequently, the `cp` has no source in the PR as presented. If the test script continues after that failed copy, `run_job` takes its normal propagation path because `$T/prop.fail` was not installed, rather than exercising the intended failure.

Reproducer that would settle both the missing file and resulting suite failure:

```sh
test -f q-system/.q-system/scripts/test/fixtures/fanout-failure-2026-12-21.log
bash q-system/.q-system/scripts/test/test-lessons-daily-publish.sh
```

**Real output:** unavailable; I have no execution tools. The static evidence supplied is the `cp` at line 585 together with this complete `pr.files` fixture list:

```text
q-system/.q-system/scripts/test/fixtures/fanout-failure-2026-12-18.log
q-system/.q-system/scripts/test/fixtures/fanout-failure-2026-12-19.log
q-system/.q-system/scripts/test/fixtures/fanout-failure-2026-12-20.log
```

I could not inspect the base tree to exclude the possibility that an unrelated, pre-existing 12-21 fixture already exists there.

## What is sound

- The summary is now constructed after `PROP_ALERTS` is known, while preserving the title, held-notice and refusal suffixes.
- The `OWN_NEWS` conditions cover the summary’s independent failure/news cases; a fan-out failure alone does not force a second notification.
- When reason extraction produces no instance alert, the summary still goes out with `propagation FAILED, see log`.
- Successful quiet runs retain the previous quiet-week behavior.
- The publish fixture installs `fanout_failure_reason.py` where the job expects it, and the `prop.fail` injection leaves all cases without that switch on the original dry-run updater path.
- I could not verify the claimed notification fingerprints, the full publish/exit suites, or callers outside the inlined diff.

**VERDICT: REQUEST CHANGES.** First add the missing 12-21 fixture, or change case 17 to use a fixture actually present in the checkout, then run `test-lessons-daily-publish.sh`. This is not a merge block for unrecoverable damage.

FINDINGS:
major|Case 17 copies fanout-failure-2026-12-21.log, which is absent from the supplied PR fixture set, so the new fanout-only regression case cannot set up its intended failure as committed|q-system/.q-system/scripts/test/test-lessons-daily-publish.sh:585
END FINDINGS
