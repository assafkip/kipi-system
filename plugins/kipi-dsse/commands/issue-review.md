---
description: Run Codex native + adversarial review against the active issue, scoped to allowed_files, capped per kind
---

Run the required reviews for the active DSSE issue. Execute in order:

1. Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" status`. Confirm an issue is loaded AND `receipts.verified` is set. If `verified` is null, stop. Tell the founder to run `/issue-verify` first. Reviewing unverified code wastes Codex runtime.

2. Pull the snapshotted scope. The runner stamped `allowed_files` into state at load/approve so mid-issue spec edits cannot expand the review surface:

   ```bash
   ALLOWED=$(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" allowed-files)
   ISSUE_ID=$(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" status | python3 -c "import sys,json; print(json.load(sys.stdin).get('issue_id',''))")
   ```

   `$ALLOWED` is a JSON array (e.g. `["q-ktlyst/.q-system/agent-pipeline/schemas/**","q-ktlyst/.q-system/scripts/**"]`). If empty, stop and tell the founder the spec has no scope.

3. Try to claim a "standard" review slot before invoking Codex:

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" record-review standard
   ```

   - Exit 0: slot claimed, proceed to step 4.
   - The cap comes from the diff's size class (the ASK-1749 tier of the committed diff against `origin/main`, read by `check_budget.size_class`): S 1 standard and 0 adversarial, M 1 and 1, L 2 and 1. No classifier, an unreadable diff or uncommitted code counts as L. `record-review standard --dry` prints the class and both caps and claims nothing.
   - Exit 2: cap reached. The runner names the cap, or the rule that refused: a second round is allowed only when the previous round RECORDED a blocker or major (founder ruling 2026-11-14), so record the previous round's findings with `issue_findings.py add` first. Otherwise stop and triage and close with the existing review. Another round needs a grant from the decision run (`python3 q-system/.q-system/scripts/review-cap-decide.py --subject issue --id <id> --review-kind <kind> --why "..."`). It grants one round only when a blocker or major is still open or the content changed since the last round, and logs every grant and refusal. The refusal prints that command only when the run would grant it; otherwise it says why none can be earned. No env var raises the cap, and the asking agent never writes the grant.

4. Ask the reviewer for the standard review against `origin/main`.

   **Who reviews: the first seat of this list that gives a complete review.** It is the list `pr-review-agent.sh` walks, from the same code:

   ```bash
   LIST="$(mktemp)"; git diff --name-only origin/main > "$LIST"
   python3 q-system/.q-system/scripts/model_route.py pick --job review --files-from "$LIST"
   ```

   - `codex:*`: `codex:review`, and `codex:adversarial-review` in step 6.
   - `bedrock:*`: `bash q-system/.q-system/scripts/fleet-run.sh review --model <seat> --prompt-file <focus text and what to read> --files-from "$LIST" --root "$PWD"`. A change with code gets a closed shell, a text gets none.
   - `claude:seat`: the Claude senior-staff-engineer subagent, on Opus.

   Build the focus text with the scope filter and the five reviewer rules inline. Why the rules: a reviewer told to find something always found something; 0 of 101 kipi-system reviews returned zero findings, and PRs spent every round without landing (ASK-6627, 2026-12-09). Same five rules as `/prd-review`:

   ```
   Scope filter: $ALLOWED
   Limit findings to changes inside these paths. Code outside these paths is out of contract for this issue. If a finding requires touching files outside this list, mark it out-of-scope explicitly and do not propose a patch.
   Report only what would hurt: a defect that breaks behaviour, loses or leaks data, lets a gate pass when it should refuse, or makes the change unshippable. Style, wording and naming are not findings.
   A pattern is one finding: when one defect shape repeats, report it once and list every place it appears.
   Later rounds review only the delta: after the first round, review only what changed since the last reviewed commit, plus code that change alters.
   A closed finding stays closed: a finding an earlier round marked fixed, rejected or deferred is not raised again.
   Zero findings approves: no findings is the normal outcome. Return approve with an empty list.
   ```

   For Codex, use `--base origin/main --background` unless the diff is trivially small (1-2 files). When the command returns, wait for completion via `codex:result` / `codex:status`. Paste the full verdict block to the founder verbatim.

   **`$REVIEW_SOURCE` / `$ADVERSARIAL_SOURCE` name the reviewer that actually ran. Never substitute one for another.**

   | Reviewer that ran | `$REVIEW_SOURCE` | `$ADVERSARIAL_SOURCE` |
   |---|---|---|
   | Codex | `codex-review` | `codex-adversarial` |
   | Claude senior-staff-engineer subagent | `claude-review` | `claude-adversarial` |
   | Kimi on Bedrock | `kimi-review` | `kimi-adversarial` |

   Pick the row for the reviewer that ACTUALLY ran. Stamping `codex-*` for a pass Codex did not run puts a false provenance record in the findings ledger — worse than being blocked, in a repo whose whole thesis is receipts. If a seat is unavailable (no credits, missing auth), ask the next one of the list and stamp what ran. Do NOT hardcode an outage into this file: a stale availability note outlives the outage and sends every later session to the wrong reviewer. `manual` and `plan` are the author's own words and the writer refuses them here by design.

   **Immediately pipe the standard-review findings to disk** (compaction hardening: if the conversation compacts after this point, the findings survive because they are on disk, not in narrative memory). Translate Codex's free-form verdict into `[{severity, body, affected_path}]`. The writer assigns sequential ids, stamps `created_at`, marks `out_of_scope=true` for paths outside `$ALLOWED`, and sets `disposition=pending`:

   ```bash
   echo '<JSON_ARRAY>' | python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_findings.py" \
     add "$ISSUE_ID" --source "$REVIEW_SOURCE" --allowed-files-json "$ALLOWED"
   ```

   If the standard review returned approve with no findings, skip the writer call for this source. Do this before invoking the adversarial pass in step 6.

   Later rounds are filtered by the writer, in code (ASK-6627): on a round after the first, a finding whose `affected_path` cites no line of the delta since the last reviewed round (write it as `path:LINE`), or that reopens a finding an earlier round closed, is dropped and logged to `<state_dir>/review/<issue>-dropped.jsonl`, not recorded. A blocker is never dropped. The prompt rules above ask for the same; this is the part that holds when the prompt does not.

5. If the size class gives adversarial 0 (an S change), skip steps 5 and 6: lean mode, no adversarial pass, and the standard review alone is the whole review. Otherwise try to claim an "adversarial" review slot:

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" record-review adversarial
   ```

   - Exit 0: slot claimed, proceed to step 6.
   - Exit 2: cap reached (1 adversarial round for M and L; `0/0` is an S change). Stop and proceed straight to closeout. Another round needs a grant from the decision run (`python3 q-system/.q-system/scripts/review-cap-decide.py --subject issue --id <id> --review-kind <kind> --why "..."`). It grants one round only when a blocker or major is still open or the content changed since the last round, and logs every grant and refusal. The refusal prints that command only when the run would grant it; otherwise it says why none can be earned. No env var raises the cap, and the asking agent never writes the grant.

6. Ask the reviewer again, from the list of step 4 (`codex:adversarial-review` for Codex), against `origin/main` with focus text built from `$ALLOWED` plus the contract directive:

   ```
   Scope filter: $ALLOWED
   Contract slice: this issue ships ONLY the change visible in the diff above. Limit findings to defects inside these paths. Do not raise edge cases that would require new follow-up issues. Do not flag pre-existing patterns in unchanged code. Do not propose architectural rewrites. If you have no defect inside the contract slice, return approve.
   Report only what would hurt: a defect that breaks behaviour, loses or leaks data, lets a gate pass when it should refuse, or makes the change unshippable. Style, wording and naming are not findings.
   A pattern is one finding: when one defect shape repeats, report it once and list every place it appears.
   Later rounds review only the delta: after the first round, review only what changed since the last reviewed commit, plus code that change alters.
   A closed finding stays closed: a finding an earlier round marked fixed, rejected or deferred is not raised again.
   Zero findings approves: no findings is the normal outcome. Return approve with an empty list.
   Recurring gap classes: within the scope filter above, also check the diff for these shapes that repeatedly ship past review (report only those the diff actually introduces): an append-only store without compaction + a bounded read in the same change; per-item enrichment before the filter; a breaking response-shape change instead of additive params/header; a persistence path not on a durable mount; a view/UI hide treated as access control (state not enforced at the action endpoint on every reachable path); one helper used for both a gate (must fail closed) and a filter (may fail open); redaction at a boundary that later code augments past; persisting the raw object instead of a redacted projection; masking by appearance instead of by recipient+necessity, or a fix that breaks the core workflow; hiding a thing that buries an open obligation; a new flag/field that does not reach every reader of the store; an overloaded field that changes meaning for existing consumers; check-then-mutate on shared state without one lock (compaction must use a separate stable lock file; guard shared counters); a health endpoint that can 500 on one bad row; a version/identity hardcoded in more than one place; a test that mutates process-global state (env, module globals) without symmetric teardown; a cross-cutting invariant with no written scope or a guard test that enumerates targets from a hand list instead of the system's routes/registries.
   ```

   Same `--base origin/main --background` pattern. Wait for completion. Paste verdict verbatim.

   **Immediately pipe the adversarial-review findings to disk** (same compaction reason as step 4):

   ```bash
   echo '<JSON_ARRAY>' | python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_findings.py" \
     add "$ISSUE_ID" --source "$ADVERSARIAL_SOURCE" --allowed-files-json "$ALLOWED"
   ```

   If the adversarial review returned approve with no findings, skip the writer call for this source.

7. If every review the size class requires completed (S: standard; M and L: standard and adversarial), regardless of verdict, even if findings exist:
   - For EACH review that returned a verdict, SAVE THE REVIEWER'S OWN OUTPUT
     to a file and record the completion against it:

   ```bash
   mkdir -p .prd-os/reviews
   # Write the reviewer's raw output verbatim. Do NOT summarise it, and do not
   # hand-write it from memory -- the file IS the evidence and it is hashed.
   # A clean pass still writes a file saying it ran and found nothing; an
   # ABSENT file and a clean review must not look the same.
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" complete-review standard \
     --verdict "<verdict>" --evidence-file .prd-os/reviews/$ISSUE_ID-standard.md
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" complete-review adversarial \
     --verdict "<verdict>" --evidence-file .prd-os/reviews/$ISSUE_ID-adversarial.md
   ```

   `record-review` in step 3 / step 5 only CLAIMED the slot; it writes no
   receipt, because at that moment the reviewer had not run. `complete-review`
   hashes the artifact, seals it to the issue, and writes `reviewed` only once
   every kind the size class requires has landed. `close` re-checks that seal,
   and re-reads the class: a change that grew after an S review needs the
   adversarial pass before it closes.

   The boundary, stated plainly: this does not PROVE a reviewer ran -- this
   command shares a trust boundary with the agent calling it. It makes the
   receipt a function of a durable artifact instead of a typed string, so an
   interrupted review, a partial workflow or a summary-from-memory produce NO
   receipt instead of a green one (Codex, PR #110 rounds 2, 3 and 6).
   - Report: "reviewed receipt recorded at <timestamp>. Findings now belong to `/issue-closeout` triage."

8. If either review failed to complete (Codex error, timeout, parse error):
   - Do NOT call `complete-review` for a review that did not return a verdict.
     Its slot stays claimed and its receipt stays unwritten, which is the
     honest record: the round was spent, the review did not finish.
   - Note: the slot was already claimed in step 3 / step 5, and a claimed round that no verdict closed is RETRIED, not recounted. Re-run `/issue-review` for the same kind: `record-review` hands back the open round (`reuse: true`) and the cap is not touched. Do not ask the decision run for this: its gate refuses a round that has no blocker, major or content change, which is exactly this state.
   - Report the failure mode. Stop.

Do not fix findings in this command. The seat from step 4 is the reviewer. Triage and disposition happen in `/issue-closeout`. Do not relaunch `/issue-review` for a round that already finished with a verdict; a repeat round past the cap needs a grant from the decision run (`review-cap-decide.py`), which the refusal names only when its gate would grant it.
