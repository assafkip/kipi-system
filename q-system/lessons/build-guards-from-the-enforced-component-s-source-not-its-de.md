---
id: build-guards-from-the-enforced-component-s-source-not-its-de
kind: methodology
title: Build Guards From the Enforced Component's Source, Not Its Descriptions
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you write a guard, policy checker, or safety layer that reasons about what another component will do (a tool, plugin, driver, or remote API), derive its rules from that component's actual implementation, not from its documentation, tool descriptions, or your mental model of it. Rules written from descriptions encode assumptions, and each review then tends to find one more input the model never imagined. You patch that case, and the next review finds another. The cycle continues until a review cap or an incident stops it.

Typical wrong assumptions that only the implementation reveals:
- An action described as local ("click", "press") can have side effects elsewhere, such as following links, opening new contexts, or changing which resource is active.
- An operation that names a target may leave the previous state in place if it fails or takes an unexpected path, such as a download instead of a navigation.
- Output you treat as harmless may include more than you expect. A "small" capture can still contain the full visible state.
- State outside the tool accumulates across calls. A text field keeps everything typed into it, not just the last input.
- Identifiers you treat as global may be scoped to a process, session, or instance.
- Batched operations may run sequentially, wait on external state between steps, and stop at the first error. Error results may also omit context that success results include.
- Input parsing has quirks. Strings may be split on whitespace, single tokens may be reinterpreted, and control characters may become commands, such as a newline acting as a submit key.
- Values you assume are sanitized, such as URLs or reported identifiers, may keep sensitive fragments intact.

Method:
1. Before writing rules, pin the exact version of the component and locate the code path for every operation and sub-action the guard covers. This includes minified or bundled code if that is all you have.
2. Build a table with these columns: the guard's assumption, what the code actually does, where in the code, and the evidence. Every rule should cite an implementation location, not a description.
3. Enumerate behavior per operation and per parameter: success paths, failure paths, side effects, input parsing, ordering, scoping, and what each result type does and does not contain.
4. Model effects that come from the environment the tool acts on, not only from the tool itself. Ask what the target system does in response to each action.
5. Re-verify the table whenever the component's version changes, and treat any undocumented behavior as a rule input.
6. If a review finds a gap, do not just patch that case. Ask which assumption produced it, then audit every rule that shares that assumption against the source.

Signal that you are doing it wrong: each review round surfaces a new category of input rather than a bug in already-modeled behavior.
