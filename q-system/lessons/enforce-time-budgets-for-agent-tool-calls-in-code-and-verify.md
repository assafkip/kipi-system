---
id: enforce-time-budgets-for-agent-tool-calls-in-code-and-verify
kind: pattern
title: Enforce time budgets for agent tool calls in code, and verify that the timeout really kills the command
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem pattern: An automated reviewer (an LLM agent that can run shell commands) has a fixed time budget to produce a verdict. It spends that budget on its own long-running commands, such as a full test suite or a large build, and the run ends with no verdict.

Why it happens:
1. The limit exists only as a prompt instruction ("don't run the whole suite") on some execution paths, while other paths enforce it in code. When several agents or backends do the same job, the one that relies on a prompt instruction will eventually ignore it. A prompt instruction is guidance, not a gate.
2. A setting named like a timeout does not actually kill the command. Some agent runtimes treat a "max command timeout" as the point where the command moves to the background. The process keeps running, and the model often polls it in a loop until the outer budget runs out. The name suggests a hard limit, but the real behavior is a soft handoff.

How to prevent it:
- Put every limit that matters in code, the same way on every path. If multiple agents or backends do the same role, list the guards each one has and close the gaps. Any limit that exists only in a prompt counts as missing.
- Own the execution where you can. Run the agent's commands through your own wrapper that enforces a wall-clock limit and kills the whole process tree, for example by sending a signal to the process group. Don't hand that job to a third-party runtime.
- Check what a timeout setting actually does before you rely on it. Write a small test in which a command deliberately runs past the limit, such as a sleep longer than the timeout. Then confirm three things: the process is gone, not backgrounded; the agent gets a clear failure result; and the agent doesn't wait on it afterward. Record the runtime version you tested, and repeat the test after upgrades, because this behavior can change between versions.
- Disable or block background or detached execution for agents with a time budget, or cap how long a background task may live.
- Keep separate budgets for single commands and for the whole run. Make each command's limit much smaller than the total, and reserve time at the end so the agent always has room to write a verdict, even a partial one such as "inconclusive: checks timed out".
- Give the agent cheap, targeted check commands (changed files only, a subset of tests) so it has a quick option and doesn't reach for the full suite.
- Treat "no verdict" as a monitored failure, not a silent skip. Alert on it, and record which command used up the budget.

RCA checklist for this class of failure: (a) Which limits are enforced in code, and which exist only in prompts? (b) Does each timeout kill the process, or only background it? (c) Can the agent block on background work? (d) Is there time reserved for producing the final output?
