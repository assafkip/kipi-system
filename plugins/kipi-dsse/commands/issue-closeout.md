---
description: Triage Codex findings via per-finding dispositions, record findings_triaged, close the active issue
---

**Autonomy contract.** This step is agent-handled, not founder-gated. Once every pending in-scope finding has a non-pending disposition (accepted/rejected/deferred) AND every accepted patch has been applied with required_checks green, close the issue automatically without founder confirmation. The founder is notified post-closeout via the final report (step 6). Founder-gated steps remain: `/issue-approve`, `/prd-approve`, `/prd-split` commit, and any mid-issue scope amendment. Disposition rationale text and patch correctness still need to meet the merge-blocker rules in step 3. Autonomy is about removing the gate prompt, not lowering the bar.

Close the active DSSE issue. Execute in order:

1. Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" status`. Confirm `receipts.verified` and `receipts.reviewed` are both set. If either is null, stop and tell the founder which step is missing. Do not relaunch `/issue-review` on your own initiative; that command has its own iteration cap.

   If the work was reviewed on its PR by the fleet reviewer (`pr-review-agent.sh`) instead of `/issue-review`, take that verdict as the standard review. Do not copy the comment by hand:

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" import-review --pr <N> --repo <owner/name>
   ```

   It refuses unless the newest `kipi/reviewer-approved` status on the PR's current head is a success, its linked comment opens with an approving verdict (the `## Verdict:` heading or the public-repo floor line `Verdict: APPROVE.`), and this tree is at that head. A required kind that already holds an approving completion is skipped and kept as it is; any other kind whose slot is at its cap refuses the import, claiming nothing. Before it claims a slot, it writes the findings of every verdict round the reviewer posted on the PR (up to the approving one) into the issue findings ledger through `issue_findings.py add`, so steps 2 and 3 have real rows. A public-repo round that states findings but posts counts only reads its rows from the reviewer's local record under `~/.config/kipi/pr-reviews/`, and refuses when there is none. The status description (`delta <base>..<sha>`, DEGRADED) is sealed with the import. It writes the comment byte for byte to `.prd-os/reviews/<issue>-<kind>-rN.md` and seals a verdict marked "imported from pr-review-agent.sh". A refused import claims no review slot. A verdict that refused the head is taken in too: its findings land in the ledger as pending and the command exits 2, so run it right after a refused review and answer each finding before the repair is pushed. One imported approve fills every kind the size class requires, standard and adversarial (founder ruling 2026-11-14: one review per issue through pr-review-agent.sh, which records as `claude-adversarial`).

2. Pull the snapshotted scope and the pending findings:

   ```bash
   ALLOWED=$(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" allowed-files)
   ISSUE_ID=$(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" status | python3 -c "import sys,json; print(json.load(sys.stdin).get('issue_id',''))")
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_findings.py" list "$ISSUE_ID" --only-pending
   ```

   The list output is JSON: each finding has `id`, `source`, `severity`, `body`, `affected_path`, `out_of_scope`. Show them to the founder one by one. Out-of-scope findings are already filtered from the gate but are still in the list for visibility.

3. Triage each pending in-scope finding using these merge-blocker rules. The disposition is the verb. Use the writer; do NOT hand-edit the JSONL. When the pull request is approved already, add `--after-approval`: the answers file is part of what the reviewer read, and changing it cancels the approval:

   - **accepted** -> correctness bug introduced by this issue's diff. Patch it now in `allowed_files`. After the patch lands, mark accepted (the `resolved_at` stamp is the receipt that the patch happened):

     ```bash
     python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_findings.py" set-disposition "$ISSUE_ID" <finding-id> accepted \
       --search 'fault pattern' \
       --rationale '<what was repaired at the place the review named>' \
       --place 'other/file.py:12=not the same: <reason>'
     ```

     Commit the patch, then look for the same fault everywhere. Each line the search still finds needs its own `--place path:line` with one sentence (`fixed: <why it still matches>` or `not the same: <reason>`).
     The code runs the search again at triage, at the stop gate and at close. An answer counts only for the file as it was: if the file changed since, answer again.

     If the patch requires re-running checks, re-run `/issue-verify`. Do NOT auto-relaunch `/issue-review`. The runner's review-rounds cap exists to break loops; you must respect it. The founder opts in if they want another adversarial pass.

   - **deferred** -> valid finding but out of contract for this issue (architectural debt, unchanged-code patterns, follow-up work). Rationale REQUIRED. Optional `--followup-issue-id` if a tracking issue exists:

     ```bash
     python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_findings.py" set-disposition "$ISSUE_ID" <finding-id> deferred \
       --rationale "tracked for follow-up: applies to all 09 agents, not just this slice"
     ```

   - **rejected** -> Codex misread scope or hallucinated the issue. Rationale REQUIRED:

     ```bash
     python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_findings.py" set-disposition "$ISSUE_ID" <finding-id> rejected \
       --rationale "codex flagged a config value that is intentionally null; design doc says null disables the feature"
     ```

4. After every pending in-scope finding has a non-pending disposition (the runner's gate counts these), check the count:

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_findings.py" count "$ISSUE_ID" --in-scope-pending
   ```

   Must print `0`. If non-zero, the gate will block close. Re-triage the remaining findings.

5. Commit the patches applied above first: `close` re-reads the size class
   from committed HEAD, and uncommitted code counts as L. Record triage, then
   close. Run these as two separate steps and STOP if the
   first one exits non-zero -- there is no `set -e` here, so a failed `triage`
   would otherwise fall through into `close` and produce a confusing second
   failure at the receipt gate:

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" triage
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" close
   ```

   `triage` recomputes the pending/invalid counts from the findings ledger and
   writes the `findings_triaged` receipt only when both are zero. It replaces
   `mark findings_triaged`, which refuses by design (ASK-402): the count was
   always computed, while the receipt was hand-stamped, so the two could
   disagree. If `triage` exits 2 it names what is still pending -- go back to
   step 3 and disposition those findings.

   If the issue title claims a gate, cap, meter, budget, ledger, guard, limit, rate or
   quota fix, `close` refuses without `--runtime-receipt <file>`: a receipt of one REAL
   call through the real caller, made with `scripts/runtime_receipt.py capture --out <file>
   -- <cmd>`. A grep or read of the source is refused as the only proof (RCA 2026-10-02).
   The receipt must belong to this issue: its command names one of the issue's
   `allowed_files`, it ran after the issue was loaded, and no other issue's close row
   already holds it. A missing `exit_code` does not skip the crash check.

   If the spec has a `run_step`, close before the merge as usual (ASK-4947). The step needs the
   deployed checkout, so it can only run later: the receipt says `after_the_merge: pending`, and
   `spec-merge-gate.py` takes that receipt. Commit the order file, the receipt, and the gate file
   and review note if there are any, in one commit with nothing else in it: the approval then stays.
   The Linear ticket stays open until the step is green. A `run_step` with an absolute or home path
   is refused, because its proof goes into a public ledger.

   `issue_runner.py run-step --pr <n> --repo <owner/name> --checkout <path>` runs the declared
   command in the deployed checkout (ASK-3829). It refuses unless the PR merged this issue's commit
   and the checkout holds that merge with nothing edited on top. A step that ran red is not pending:
   `close` refuses until it is fixed and run again.

   `close` re-runs the gate as a final check (receipts present + zero in-scope pending findings + no invalid dispositions), flips `status: closed` in the spec, and clears the state file. Do not edit the spec or state file manually to bypass it.

6. Produce a final report for the founder:
   - Issue id + title
   - Files changed (git diff summary against `origin/main` for the issue branch or merge commit range)
   - Checks that passed (the `required_checks` list)
   - Review rounds used (from state's `review_rounds`)
   - Triage summary: count of accepted / deferred / rejected, and how many of those were out-of-scope (informational only)
   - Spillover report: run `prd_runner.py spillover list`. For each item this issue touched, report the item, the resolving issue, the fix, and how it affected the system. Any out-of-scope finding noticed during the work MUST already be captured (`prd_runner.py spillover add`); `gates run` must be green (no open spillover) before the issue is truly done.
   - Next suggested action (merge, open follow-up issue from any deferred finding's `followup_issue_id`, next issue in queue)

If `close` exits non-zero, the runner names what is missing (receipt or pending finding id). Re-run `status` and `issue_findings.py list --only-pending` and report. Do not edit the spec or state file manually to bypass the gate.

The closeout command never re-runs Codex on its own. If the founder wants another review pass after patches, they explicitly invoke `/issue-review` (which will block at the iteration cap unless a grant from the decision run, `review-cap-decide.py`, covers a round).
