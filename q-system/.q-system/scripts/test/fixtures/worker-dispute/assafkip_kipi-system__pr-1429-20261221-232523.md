### Earlier findings

`comments.txt` was not included in the inlined material, and I have no file access, so I could not enumerate the earlier blockers/majors or truthfully mark them FIXED or STILL LIVE. I also could not run the changed test or inspect additional callers.

### New finding

- **major — The delta restores the duplicate, unstable summary alert on fan-out-only failures, leaving the PR’s original duplicate-Linear-ticket failure live.**  
  **Location:** `q-system/.q-system/scripts/lessons-daily.sh:606`

  The new condition removes the `PROP_ALERTS`/`OTHER_ATTN` guard. Consequently, a non-quiet failure with per-instance alerts reaches `notify "$MSG"` at line 609 as well as notifying each `$PROP_ALERT`. This is not merely a comment discrepancy: the changed test explicitly requires both notifications for `"$REAL_FAIL"`:

  ```text
  summary_case "the summary is sent beside the instance alert" "$REAL_FAIL" both
  ```

  Its `both` branch passes only when `notify.txt` contains both:

  ```text
  Fleet learning... · propagation FAILED: 1 alert(s) sent on their own
  lessons-daily fan-out: ...
  ```

  **Reproducer:** `bash q-system/.q-system/scripts/test/test-lessons-daily-exit.sh`  
  I could not execute it in this no-tools review. The source-level result above is nevertheless explicit in the test’s PASS predicate, and the PR supplies the relevant real fingerprint output:

  ```text
  12-18 and 12-19 summaries: d07aa0617ab99cee
  12-20 and 12-21 summaries: 6219599b04f0ef3e
  New per-instance line on all four real days: 34666604fb55899d
  ```

  The new head comment expressly says that the summary still carries the streak escalation. Thus the stable per-instance fingerprint does not stabilize the complete notification set: the summary remains a second alert shape and can change fingerprint again when the streak text appears. In an unattended run, that recreates the additional Linear ticket/ticket split this PR set out to eliminate. I could not independently recompute the fingerprints for the exact head wording.

  Restore summary suppression when the per-instance alerts carry the same failure and there is no independent news, or move the independently needed information into the stable alert rather than notifying both shapes.

### What is sound

- The per-instance notification loop remains intact and still sends each instance alert separately before the summary logic.
- A summary with no instance alert is still sent.
- The existing quiet-week suppression condition is unchanged.
- The updated `both` test is not vacuous: it checks for both the summary and the instance-headed line. The problem is the behavior it now codifies, not an assertion that cannot fail.

**VERDICT:** REQUEST CHANGES. First fix the failure-day summary notification at line 606 so the stable per-instance alert is not accompanied by the streak-dependent duplicate summary alert.

FINDINGS:
major|The delta again notifies the streak-dependent failure summary alongside stable per-instance fan-out alerts, recreating the second alert shape and duplicate Linear-ticket split this PR set out to remove.|q-system/.q-system/scripts/lessons-daily.sh:606
END FINDINGS
