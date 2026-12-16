---
id: measure-the-end-state-under-the-consumer-s-runtime-and-bind-
kind: methodology
title: Measure the End State Under the Consumer's Runtime, and Bind Producer to Consumer
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a generated artifact (a cache, map, index, or lookup table) is produced by one process and consumed by another, two failure modes tend to combine: the fix is argued rather than measured, and nothing forces the producer's environment to match the consumer's.

1. Define the success metric before building the mechanism. Pick a concrete, observable number that reflects the real goal, such as how many entries are actually usable by the consumer, or how much work the artifact removes on one real input. Write down the expected value.

2. Measure against the real artifact in the real consuming environment. Unit tests with synthetic fixtures prove the mechanism works. They do not prove the shipped artifact is effective. After every change, run the metric with the runtime version and configuration the consumer actually uses (for example, the version pinned in CI). A result of zero or near-zero means the work is not done, no matter how correct the mechanism looks.

3. Use the measurement from the first iteration. If the instrument exists early, run it as soon as the first version of the mechanism exists. Do not wait for a reviewer to ask. Each review round that ends without a measured end state is a round spent on argument.

4. Tie the producer's environment to the consumer's. If the artifact is only valid for a specific runtime or version, enforce that in the generation step itself. Either run generation under the pinned version, or have it fail or warn loudly when the versions differ. Do not rely on whoever runs the refresh to remember.

5. Make the consumer refuse an inert artifact. Add a guard, in CI or at load time, that fails when the artifact has zero (or implausibly few) usable entries for the current environment. This turns a silent regression into a visible failure the next time someone regenerates the artifact in the wrong environment.

6. In review, ask "what is the measured end-state number under the consumer's environment?" rather than "does the mechanism look right?"
