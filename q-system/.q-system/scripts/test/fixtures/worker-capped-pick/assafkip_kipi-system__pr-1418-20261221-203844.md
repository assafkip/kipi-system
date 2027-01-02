## Earlier findings

Could not settle the earlier findings: `comments.txt` was not inlined, and I have no file tools. Consequently, no earlier blocker, major, or minor can honestly be marked FIXED or STILL LIVE. I also could not run `test_improve_ground_gate.py`, inspect additional callers, or execute the reproducers below.

## New findings

**major — A lesson ticket is still dispatched without a scope when step 0 fails or returns an unrecognized decision, contrary to the new “only with a named target and check” contract.**  
`q-system/.q-system/scripts/linear-worker.sh:3595`

The learned-lesson branch handles `build` and `needs-scope`, but has no final failure branch. If the gate produces no usable JSON, `LESSON_DECISION` becomes empty, `LESSON_SCOPE_BLOCK` remains empty, and execution reaches the unchanged dispatcher prompt at line 4200. The previous comment explicitly allowed unknown answers to use the ordinary path; this delta removes that statement but does not close the path.

Reproducer, not run because no execution tools are available: in a temporary worker copy, make `improve-ground-gate.py` emit invalid JSON while exiting successfully, then trace a learned-lesson ticket through the dispatch path:

```sh
bash -x q-system/.q-system/scripts/linear-worker.sh \
  >"$TMPDIR/lesson-gate-failure.log" 2>&1
```

Expected trace from the inlined control flow, **not real command output**:

```text
LESSON_DECISION=''
LESSON_SCOPE_BLOCK=''
PROMPT="You are Sana, the kipi Systems Engineer, working Linear issue ..."
```

The actual dispatch command, environment, and exit status remain unverified. At 3am, the learned-lesson case must fail closed: an empty or unrecognized decision should log the gate failure and skip or stop the ticket rather than reach `PROMPT` without a scope.

## What is sound

- Strict holder selection now requires a named code target, all required distinctive terms, and a negative case before returning `already-done`; the lexical target fallback is confined to build scoping.
- A capitalized novel term with `df == 0` remains required, so capitalization alone does not excuse its absence from a proposed holder.
- An empty required-term set cannot establish an `already-done` holder.
- The scope block is reset for both lesson and non-lesson tickets, preventing a previous ticket’s scope from leaking into a later prompt.
- The `needs-scope` JSON result has empty target and test fields, and the normal `build` result carries both fields into the worker prompt.
- I could not verify the worker’s outer queue behavior, final exit status, other callers, or test results from the supplied text.

**VERDICT: REQUEST CHANGES.** First close the learned-lesson fall-through so no ticket can reach dispatch unless step 0 returned `build` with nonempty target and test fields.

FINDINGS:
major|A learned-lesson ticket still falls through to an unscoped dispatch when step 0 yields an empty or unrecognized decision.|q-system/.q-system/scripts/linear-worker.sh:3595
END FINDINGS
