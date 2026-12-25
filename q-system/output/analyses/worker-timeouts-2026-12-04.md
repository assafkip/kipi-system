# Worker timeouts: what each timed-out run was doing at the kill (ASK-6415)

Date: 2026-12-04. Owner: Sana. Decides: ASK-6416 (step 1 of
`q-system/output/plans/harness-audit-followup-2026-12-04.md`).

## Result

29 of 52 distinct worker runs hit the 1800s wall clock (run-duration lines with
secs >= 1795 in `~/.config/kipi/linear-worker.log`, 2026-11-28 to 2026-12-04).
All 29 were joined to their transcript.

| Class | Runs | Detail |
|---|---|---|
| Still producing at the kill | 20 | 13 had successful Edit/Write calls in the last 10 min; 7 were running Bash, Read, git or gh calls that kept returning, with no edit in the window |
| Waiting | 9 | 5 on one long call (Bash 5.1, 5.3, 5.3, 10.2 min; Agent 24.8 min); 4 had ended their turn and the process stayed alive 0.2, 2.3, 2.4 and 12.0 min until the kill (3 of the 4 had launched 3 to 8 background tasks) |
| Blocked by a guard | 0 | rules apply in order, so blocked is checked only on runs that were not waiting. ASK-1072 (last run) had 3 denials in 5 window results (60%) but had ended its turn, so it counts as waiting. No other run reached half |
| Looping | 0 | no run repeated one identical call 3 or more times in the window without an edit |
| Total | 29 | |

What the 29 left behind (log lines for the issue within 15 min after the kill):
14 had a PR number, 7 had a WIP commit, 20 had a PR or a WIP commit. 9 had neither.

Denials are common but not what the runs were doing when the clock ran out: over
the 29 whole runs (main plus subagent transcripts) there were 1816 ok results, 301
CLI permission refusals, 165 PreToolUse hook denials and 83 other errors. 26 of 29
runs had at least one hook denial. That is step 2's input, not step 1's.

## What this decides for step 1 (ASK-6416)

20 of 29 (69%) were still producing at the kill. Those runs never saw the clock,
so they could not commit or open the PR before it. Telling the worker the limit
can move these 20. It cannot move the 9 waiting runs: 5 were inside one long call
and 4 had already stopped. Step 1 goes ahead.

The 4 "turn ended, process alive" runs are a separate defect: a headless run that
has finished its turn stays alive while background tasks run, and the worker then
counts it as a timeout. Captured as a spillover (see the ticket), not in step 1.

## Method

Scripts and the per-run table are in `worker-timeouts-2026-12-04-method/`. They
read counts, timestamps and tool names only; no transcript text is copied.

1. `join_timeouts.py`: parse distinct run-duration lines, keep secs >= 1795, join
   each to the run-tokens row with the same ticket written 0 to 600 s before the
   line (the old code wrote the row just before the line), then find
   `~/.claude/projects/*/<session>.jsonl`. 29 of 29 joined.
2. `classify.py`: window W is the last 10 minutes before the kill. Rules, first
   match wins, written before the table was read:
   - waiting: the model's turn had ended (a stop_hook_summary after its last tool
     call), or a main-session call was pending at least 3 minutes at the kill. A
     call the kill interrupted gets its error result stamped at the kill, so a
     result within the last 60 s counts as pending. A pending Agent call whose
     subagent returned results in W is not waiting.
   - blocked: at least half of W's results are hook denials or CLI permission
     refusals, and no Edit/Write succeeded in W.
   - looping: one identical call (tool plus input) ran 3 or more times in W, and
     no Edit/Write succeeded in W.
   - producing: everything else.
3. Known answers: two runs were read by hand before the rules ran. ASK-5451's
   first timeout had one Bash call open from minute 24.9 to the kill; ASK-343's
   run ended its turn at minute 27.7. The classifier put both in waiting with
   those details.
4. Negative self-test: `selftest.py` builds five synthetic transcripts (blocked,
   looping, long call, turn ended, producing) and checks each lands in its class.
   PASS. With the blocked threshold changed to an impossible 9.5, it FAILS with
   blocked read as producing, so the test can fail.
5. `pr_after.py`: the PR or WIP count above.

Limits: the window rule decides one class per run, from the last 10 minutes. A run
that looped at minute 15 and recovered is producing here. The PR count reads log
lines, so a PR the agent opened and the log never named is missed.

## Before numbers (for the step 1 after measure)

- Timeout share: 29 of 52 distinct run-duration lines (56%).
- Timeouts with a PR or WIP commit: 20 of 29.
- Still producing at the kill: 20 of 29.
- run-tokens rows with a non-empty pr: 0 of 218.

## Control

**Known-answer case:** the same `python3 -I` read over the same 218 run-tokens rows
returned a non-zero `requests` on 218 and a non-empty `session` on 218, so the
reader sees populated fields; the empty `pr` is in the data, not the query.

**Known-answer case:** the zero blocked and zero looping counts come from a
classifier that put the synthetic blocked and looping transcripts in those classes
(`selftest.py` PASS), and that fails when the blocked rule is broken.
