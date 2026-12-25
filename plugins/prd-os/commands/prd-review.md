---
description: Review the active PRD with Codex and stream normalized findings to JSONL
allowed-tools: Bash
---

Review the active PRD against `templates/review-rubric.md`. The rubric defines
six dimensions (problem clarity, scope discipline, atomic decomposition, risk
surface, dependencies, recurring gap classes) and the severity scale
(blocker | major | minor | nit). Dimension 6 points at `templates/gap-classes.md`,
the catalog of defect shapes that repeatedly ship past review.

Do not hand-edit the findings JSONL. Do not pass raw Codex output to the writer
verbatim. The writer accepts ONLY `{severity, body}` objects (plus the optional
`finding_class` and `cites`); other keys are rejected. This is the deterministic normalization layer — its whole purpose is
to refuse drifted Codex output shape.

## Reviewer rules

Hand these five rules to the reviewer as part of its focus text, word for word,
whichever reviewer runs (Codex or the Claude subagent). Why: a reviewer told to
find something always found something. 0 of 101 kipi-system reviews returned zero
findings, and most later-round findings sat in code the previous fix wrote, so
work used every round and did not land (ASK-6627, 2026-12-09).

```
Report only what would hurt: a defect that breaks behaviour, loses or leaks data, lets a gate pass when it should refuse, or makes the plan unbuildable. Style, wording and naming are not findings.
A pattern is one finding: when one defect shape repeats, report it once and list every place it appears.
Later rounds review only the delta: after the first round, review only what changed since the last reviewed version, plus code that change alters.
A closed finding stays closed: a finding an earlier round marked fixed, rejected or deferred is not raised again.
Zero findings approves: no findings is the normal outcome. Return approve with an empty list.
```

Steps:

1. Resolve the active PRD:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/prd_runner.py" status
```

Capture the `prd_id` and `spec_path` from the JSON output. If no PRD is active, stop and tell the author to run `/prd-start` first.

1b. Claim the review round BEFORE the reviewer runs (ASK-6627). Rounds are counted and capped in code, not in this prompt:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/prd_runner.py" review-round "<prd-id>" --kind standard   # or --kind adversarial
```

   - Exit 0: round claimed. Standard allows 2 rounds and adversarial 1.
   - Exit 2: the cap is reached, or round 2 was refused because round 1 recorded no blocker or major (founder ruling 2026-11-14: a second round only for a blocker or major, delta only). Stop. Do not run the reviewer. Triage what is already recorded. Another round needs a grant from the decision run (`python3 q-system/.q-system/scripts/review-cap-decide.py --subject prd --id <id> --review-kind <kind> --why "..."`). It grants one round only when a blocker or major is still open or the content changed since the last round, and logs every grant and refusal. The refusal prints that exact command only when the run would grant it; otherwise it says why none can be earned. No env var raises the cap, and the asking agent never writes the grant.
   - The writer claims a round itself when you skip this step, so skipping it skips nothing, it only moves the refusal after the reviewer ran.

2. Read the PRD body, `templates/review-rubric.md`, and `templates/gap-classes.md`.

   **Who reviews: the first seat of this list that gives a complete review.** It is the list `pr-review-agent.sh` walks, from the same code:

   ```bash
   LIST="$(mktemp)"; echo "<path of the PRD>" > "$LIST"
   python3 q-system/.q-system/scripts/model_route.py pick --job review --files-from "$LIST"
   ```

   - `codex:*`: Codex.
   - `bedrock:*`: `bash q-system/.q-system/scripts/fleet-run.sh review --model <seat> --prompt-file <focus text and what to read> --files-from "$LIST" --root "$PWD"`. A change with code gets a closed shell, a text gets none.
   - `claude:seat`: the Claude senior-staff-engineer subagent, on Opus.

   Run the reviewer against all three (the gap-classes catalog is what dimension 6 evaluates against), with the five reviewer rules above in the focus text. Codex may return prose, markdown, or malformed JSON. That is expected.

3. Translate Codex's findings into the writer's input shape: a JSON array where every element is EXACTLY `{"severity": "blocker|major|minor|nit", "body": "one concrete concern"}`. One concern per element. No extra keys beyond the optional `finding_class` and `cites`, no nesting. If Codex flagged the same concern twice, deduplicate. On a round after the first, add `"cites": "<prd-id>.md:LINE"` (a bare `LINE` also works) to every element: the writer keeps a later-round finding only when it cites a line of the PRD text that changed since the last reviewed version and does not reopen a closed finding. A blocker is never dropped. Dropped findings are printed and logged in `<findings_dir>/<prd-id>-review-rounds.jsonl`, not recorded.

4. Record the review.

   - If the array has at least one item, append via the writer. The writer assigns sequential ids, stamps `created_at`, sets `disposition: pending`, validates every field, AND stamps the PRD frontmatter with the review proof (`codex_reviewed_at` plus `reviewed_by: <source>`) as a side effect. That stamp is the approval gate's proof that a real reviewer ran:

   ```bash
   echo '<JSON_ARRAY>' | \
     python3 "${CLAUDE_PLUGIN_ROOT}/scripts/findings_writer.py" \
     add "<prd-id>" --source <SOURCE>
   ```

   - If the reviewer found nothing (clean pass), do NOT fabricate findings. Stamp the PRD with `record-review` so the approval gate can still fire:

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/findings_writer.py" \
     record-review "<prd-id>" --source <SOURCE>
   ```

   **`<SOURCE>` names the reviewer that actually ran. Never substitute one for another.**

   | Reviewer that ran | Standard pass | Adversarial pass |
   |---|---|---|
   | Codex | `codex-review` | `codex-adversarial` |
   | Claude senior-staff-engineer subagent | `claude-review` | `claude-adversarial` |
   | Kimi on Bedrock | `kimi-review` | `kimi-adversarial` |

   Pick the row for the reviewer that ACTUALLY ran. Stamping `codex-*` for a pass Codex did not run puts a false provenance record in the findings ledger — worse than being blocked, in a repo whose whole thesis is receipts. If a seat is unavailable (no credits, missing auth), ask the next one of the list and stamp what ran. Do NOT hardcode an outage into this file: a stale availability note outlives the outage and sends every later session to the wrong reviewer. `manual` and `plan` are the author's own words and the writer refuses them here by design.

   Without the stamp, `/prd-approve` will refuse to advance the PRD — that is the intended behavior. Do not try to work around it.

5. Advance the PRD to `in-review` so the findings gate will block approval:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/prd_runner.py" advance in-review
```

6. Tell the author to triage with `/prd-triage`. Show the count of new findings and the severity breakdown (or "0 findings, clean pass recorded" if the review was clean).
