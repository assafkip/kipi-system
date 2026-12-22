Earlier findings: **NOT VERIFIED** — `comments.txt` was not included in the inlined inputs, and I have no file tools, so I cannot honestly mark the individual earlier blockers, majors, or minors FIXED or STILL LIVE.

- **major — The new work-term requirement disables the existing spend-ruling exit for the lesson about counting runs, allowing a canonically forbidden ticket to fall through toward a build.**  
  `q-system/.q-system/scripts/improve-ground-gate.py:97`

  `_rule_for_spend_lesson` now requires a `WORK_TERMS` match in addition to spend and cap matches. The unchanged `LESSON_7645` title is:

  > Count runs already in flight before letting a shared budget admit another one

  Its spend term is `budget` and its cap term is `admit`, but its work unit is the plural `runs`. `WORK_TERMS` contains `run`, not `runs`, and none of its other entries occur in that title. Consequently, the new conjunction fails and the function returns before reading the canonical ruling. The unchanged test `test_lesson_step0_a_spend_hold_names_the_ruling_and_its_test_not_build` therefore cannot obtain the required `won't-fix` decision. In the worker, that removes the no-build protection for this existing spend-admission lesson.

  Reproducer:
  ```sh
  python3 -m pytest -q q-system/.q-system/tests/test_improve_ground_gate.py::test_lesson_step0_a_spend_hold_names_the_ruling_and_its_test_not_build
  ```
  Real output: **not available; no commands could be run in this review**. The static trace is `SPEND_TERMS ∩ query = {budget}`, `CAP_TERMS ∩ query = {admit}`, and `WORK_TERMS ∩ query = ∅`, so `_rule_for_spend_lesson` returns `None` and the test’s `out["decision"] == "won't-fix"` assertion fails. I could not execute the test or inspect the omitted `_words` implementation.

**What is sound**: By static inspection, lexical overlap alone no longer produces `already-done`; the explicit path requires a matching published lesson title, `id` and `held_by`, a tracked test, the lesson ID in that test, negative evidence, and a named target. The missing-ID, missing-`held_by`, missing-negative, and lexical-only fixtures exercise those rejections. Restricting marker detection to the first line prevents an ordinary ticket’s body quotation from entering the lesson path. Both no-build dry-run outcomes now emit `[dry] would work`, and spend words confined to the body no longer trigger a ruling. No tests were executed because this reviewer has no execution tools.

**VERDICT:** REQUEST CHANGES. First restore the existing `LESSON_7645` spend-ruling behavior—its plural `runs` must satisfy the work-unit requirement—and make the unchanged ruling test pass.

FINDINGS:
major|The new WORK_TERMS requirement misses the existing spend lesson's plural "runs", so its canonical won't-fix exit is skipped and the ticket can fall through toward a forbidden build.|q-system/.q-system/scripts/improve-ground-gate.py:97
END FINDINGS
