# RCA: PR #1202 (ASK-6627) reached the 3-round review cap with three findings still open

**Date:** 2026-12-15
**Trigger:** round-3 review of PR #1202 at head d1808d6f, verdict REQUEST CHANGES. Source: the round-3 PR review file for PR 1202 (fleet reviewer output, 2026-12-15 10:17).
**Surface-fix commit:** none. This RCA is the fresh-agent step the 3-round cap calls for. No code was changed.
**Structural-fix commit:** none yet; see action items.

## What happened

PR #1202 replaces the founder cap-override with a decision run. The run is `q-system/.q-system/scripts/review-cap-decide.py`. It writes a grant only when its gate passes and a judge agrees. Both runners (`plugins/kipi-dsse/scripts/issue_runner.py`, `plugins/prd-os/scripts/review_rounds.py`) read the grant and lift the cap for one round.

- Round 1 and 2: the override command lost its JSON quotes in the shell (fixed by removing the override), and the import-review precheck printed "review cap reached" for a kind below its cap (still live at round 3).
- Round 3 (head d1808d6f): two majors and one minor stay open.
  - Major 1: `issue_runner.py` import-review precheck (about line 2825) still folds the cap rule and the second-round rule into one boolean, `would_claim`. It prints "review cap reached for standard: 1/2" for a kind below its cap. It points at a grant that cannot be earned.
  - Major 2: an issue round that was claimed but whose reviewer never returned has no retry path. The runner refusal and `issue-review.md` (about line 129) both send the agent to the decision run. The decision run's gate (`review-cap-decide.py`, `gate()`, about line 116) refuses that state.
  - Minor 3: `review-cap-decide.py` raises `FileNotFoundError` and logs nothing when the resolved runner has no `review_cap_grants.py` beside it.

## Surface symptom

Round-3 reproducers from the reviewer:

- Major 2, ran as a pytest probe: claim standard round 1, codex "dies", retry returns rc 2 ("a standard round 2 needs round 1 to have recorded a blocker or major ... Round 1 recorded no findings"), then the decision run returns rc 2 with "no open blocker or major and no new delta since the last round". Grants written: False.
- Minor 3: calling `run()` with an empty `--repo-root` and a temp ledger dir ended in `FileNotFoundError` at the marketplace path. Exit 1, no decisions row.
- Major 1: reproducer in the review file; message text observed is "review cap reached for standard: 1/2".

## Surface root cause

Three local defects:

- Major 1: `issue_runner.py` import-review loop (about line 2825) reads `dry["would_claim"]` and prints a fixed "review cap reached" string. `cmd_record_review --dry` returns a bare boolean, so the caller cannot tell a cap refusal from a second-round refusal.
- Major 2: `_round_verdict` refuses round N+1 unless round N recorded a blocker or major. `review-cap-decide.py:gate` grants only on an open blocker or major, or a content delta. A claimed round with no verdict has neither. Both refuse the same state.
- Minor 3: `run()` calls `_load_grants_module(runner)` (about line 191) with no guard, and `log_path` is built from the module it loads. Failure comes before any log row can be written.

## Structural root cause

### Root cause #1: the grant gate was designed from the happy path of evidence

type: implicit-contract

The gate asks "is there evidence that another round pays off?" and defines evidence as findings or a delta. It never asks the earlier question: "did the last round finish at all?". A round that never returned produces no findings and no delta, so the gate reads it as "no reason for another round". The gate and `_round_verdict` share the same premise, so they refuse the same state with no exit between them.

### Root cause #2: the issue runner claims the slot before the reviewer runs, and the PRD side does not

type: code-defect

`cmd_record_review` increments `review_rounds` and appends the `review_log` entry at claim time. `issue-review.md` step 8 says that is deliberate: "the round was spent, the review did not finish". `review_rounds._open_claim` on the PRD side reuses an uncompleted claim of the same kind, so a retry re-enters the same round. The two runners diverged on open-claim reuse. The grant design copied the PRD behavior in the docs and the issue behavior in code.

### Root cause #3: the checks that existed could not reach the failing states

type: missing-test

The change's tests and mutation run covered the reader (grant validity, replay, cross-id, cross-kind, cross-digest, self-grant) and the gate (open finding or delta). The failing states sit outside both:

- a claim with no completion (a lifecycle state between two events);
- the text and branch path of the precheck (which of two rules refused);
- a resolver that returns a path with a missing sibling module (an environment state).

Class of check missing: a state-machine walk. Enumerate every `(claim, complete, findings, delta)` combination and assert each one has an exit. The mutants flipped conditions inside the gate and the reader. No mutant removed a state the gate must handle, so none could fail on a state that was never built as a test.

### Root cause #4: one boolean carried two reasons

type: code-defect

`would_claim` is a boolean that stands for "cap reached" and for "second round not earned". The caller wrote one message for both. Any refusal that has two causes needs the cause in the return value, not in a message the caller guesses.

## Verification

Evidence from the round-3 review, which I read in full, and from the code at d1808d6f:

- Ran: read `_round_verdict`, `cmd_record_review` and the import-review precheck in `issue_runner.py`; `gate`, `_load_grants_module` and `run` in `review-cap-decide.py`; `_open_claim` in `review_rounds.py`. Confirmed the three code paths match the review's description: `_open_claim` reuses an uncompleted claim, and `cmd_record_review` has no such reuse.
- Observed in the review: 57 passed in the three review test files, 15, 43 and 41 passed in the adjacent files. All green while the three findings were live. That is the evidence the tests could not see these states.
- Not re-run here: the reviewer's reproducers. This RCA is a document and the brief says not to run tests. The first red test below is the first proof the claim holds.

Proposed proofs, each fails first and then passes:

- Finding 1: a red test named `test_import_precheck_names_the_second_round_rule_below_the_cap`. Mutant: restore the single "cap reached" string. The test fails on the mutant.
- Finding 2: a red test named `test_a_claimed_round_with_no_verdict_is_retried_not_refused`. Mutant: delete the open-claim reuse. The test fails.
- Finding 3: a red test named `test_a_runner_without_a_grants_module_is_a_logged_refusal`. Mutant: remove the guard. The test fails with `FileNotFoundError`.

## Contributing factors

- The 3-round cap itself was the thing under repair. Each round reviewed the delta since the previous round (rule 11 of the iteration-speed rules), so the claim-without-completion state was only visible once the override was deleted in round 2. Deleting the only escape hatch is what exposed the missing retry path.
- `issue-review.md` step 8 and the runner refusal both name the decision run as the remedy. The docs promised an exit that the gate refuses. No test reads the docs and the gate together.
- The twin readers (`review_cap_grants.py` in two runners) are held byte-identical by a test. The twin runners' claim behavior has no such test.
- The live install has no `review_cap_grants.py` twin yet, so finding 3 is reachable on the first real run, not only in a fixture.

## Fixes shipped

- Surface fix: none. The round-3 findings are open at d1808d6f.
- Structural fix: none yet. The next work unit below ships it.

## Action items

- [ ] Finding 2 (major): make the issue runner reuse an uncompleted claim. In `plugins/kipi-dsse/scripts/issue_runner.py`, `cmd_record_review`, find the last `review_log` entry of this kind with no matching completion and return it instead of incrementing `review_rounds`. Mirror `review_rounds._open_claim`. Red test: `test_a_claimed_round_with_no_verdict_is_retried_not_refused` in `plugins/kipi-dsse/tests/`. It claims standard round 1, records no verdict, calls `record-review` again, and expects rc 0 and `review_rounds == 1`. Mutant: remove the reuse branch. The test must fail with rc 2. Fallback if reuse is rejected: have `review-cap-decide.py:gate` treat "claim with no completion" as evidence, and add a state-walk test. Pick one, not both.; owner: fresh sana run on ASK-6627; type: code
- [ ] Finding 1 (major): split the two refusals. In `plugins/kipi-dsse/scripts/issue_runner.py`, make `cmd_record_review --dry` return the refusal reason (cap vs second-round rule), and make the import-review precheck (about line 2825) print that reason, naming the grant only when a grant can be earned. Red test: `test_import_precheck_names_the_second_round_rule_below_the_cap` in `plugins/kipi-dsse/tests/test_import_review.py`. It uses an L issue with standard round 1 recorded as nothing severe, and asserts stderr does not contain "cap reached". Mutant: put the single "cap reached" string back. The test must fail.; owner: fresh sana run on ASK-6627; type: code
- [ ] Finding 3 (minor): guard the module load. In `q-system/.q-system/scripts/review-cap-decide.py`, `run()` around `_load_grants_module(runner)` (about line 191), catch `FileNotFoundError` and `ImportError`, write a refused decisions row to a ledger path that does not need the module, and return 2. Do the same for the `no runner found` exit at about line 189. Red test: `test_a_runner_without_a_grants_module_is_a_logged_refusal` in `q-system/.q-system/tests/test_review_cap_decision.py`, using an empty `--repo-root` and a temp `--ledger-dir`, asserting exit 2 and one logged row. Mutant: remove the guard. The test must fail with `FileNotFoundError`.; owner: fresh sana run on ASK-6627; type: code
- [ ] Add a state-walk test for both runners: every `(claimed, completed, findings, delta)` combination has either a claim path or a grant path. This is the check class that was missing. Mutant: make the gate refuse the claim-without-completion state. The walk must fail.; owner: fresh sana run on ASK-6627; type: test
- [ ] Add one test that reads the remedies in `issue-review.md` (about line 129) and the runner refusal, runs the named command against the refused state, and asserts it does not refuse. A remedy that is refused by construction fails the test.; owner: fresh sana run on ASK-6627; type: test
- [ ] Continue PR #1202 as a NEW work unit, not round 4 of this one: a fresh sana run on ASK-6627 starts from this file, makes the three fixes above on the PR's worktree (branch head d1808d6f), and requests a fresh review that reads only the delta since d1808d6f. Named owner: that fresh sana run on ASK-6627. Starts after this file is committed.; owner: fresh sana run on ASK-6627; type: process

## Lessons

- A gate that grants on evidence needs an answer for "no evidence because the work did not finish". Treat an unfinished step as its own state with its own exit.
- When two runners share a contract, test the lifecycle on both. Byte-identical readers do not make the claim behavior identical.
- A doc that names a remedy is a claim. Run the remedy against the refused state in a test.
- Mutants must remove states, not only flip conditions inside the states the author already thought of.
- A refusal with two causes returns the cause. The caller must not guess the message.
