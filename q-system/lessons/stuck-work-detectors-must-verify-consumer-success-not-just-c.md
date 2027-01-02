---
id: stuck-work-detectors-must-verify-consumer-success-not-just-c
kind: methodology
title: Stuck-Work Detectors Must Verify Consumer Success, Not Just Consumer Existence
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: a system has several detectors meant to catch stalled or stuck work. They all fire during an incident, and none of them causes any recovery. The detectors look healthy because each one checks something easier than the outcome that matters.

1. Check whether the consumer succeeds, not just whether one exists.
- A common latent defect is a detector that passes an item as long as it names a responsible handler. Examples are a worker, queue, or script that is supposed to act on it.
- If every detector points at the same handler and that handler is failing most of its runs, every detector stays green or only adds to a count.
- Audit the contract. Search the codebase for every reader of the status markers or failure strings the handler emits. If only the handler itself and maybe a test read them, nothing is watching outcomes.
- Close the missing link from consumer outcome to alert. Track the consumer's success rate. When it falls below a threshold, emit one alert that names the dominant failure or refusal reason.
- Repair the existing detector whose stated purpose already covers this, for example one built on the rule that a name alone never passes. Adding yet another detector just adds more noise.
- Add a test where the named consumer exists but fails. The detector must go red.

2. Rule out environmental causes before escalating.
- Escalation ladders for stuck work usually assume the work item is hard: retry with another runner, rescope, split, or open a root-cause task. They rarely consider that the environment refused the work. Examples are permission or identity rejections, a broken toolchain, or quota limits.
- In that case, splitting or retrying multiplies work. Parents get closed as done with no real output, and the children inherit the same environmental failure.
- Add a first step to the ladder, before any other escalation, that classifies the cause. Count environmental refusals in the item's run logs. If they dominate, stop escalating the item and route one alert to whoever owns the environment.
- Verify the healing step does not mark work complete when nothing was actually produced, such as zero committed changes.

3. Make sure flood controls and schedules cannot silence the important signal.
- Rate limits and intake budgets keyed on a coarse identity, such as one detector name for many distinct conditions, let stale or low-value messages use up the budget. Then critical lines, such as 'the worker is down', get dropped repeatedly.
- Key budgets on condition or severity, not just source. Let critical conditions bypass or preempt the budget, and expire stale repeats.
- Check that deadman switches, sweep schedules, and business-day calendars still run during the periods when failures accumulate unattended, such as weekends and holidays.
- Monitor the suppression layer itself. Count how many messages each breaker refused. A high refusal count on a critical condition should be an alert in its own right.

General checks:
- Every detector should be traceable to an action that heals or escalates.
- Every handler that detectors rely on should have its success rate observed.
- Every suppression mechanism should report what it suppressed.
- Run a fault-injection drill: make the main consumer fail for an environmental reason and confirm exactly one actionable alert arrives with the right cause, with no runaway splitting and no silenced alerts.
