---
id: gate-review-rounds-on-ci-status-and-don-t-trust-grep-to-find
kind: methodology
title: Gate review rounds on CI status and don't trust grep to find all covering tests
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem pattern: a change gets approved even though the authoritative CI check is failing. Three gaps usually combine to cause this.

1. Name-based test selection misses invariant tests.
Selecting local tests by searching for the changed module's name only finds tests that import or mention that module. Repository-wide audit tests work differently. They scan the live source tree for a string literal, a call pattern, or a registry entry. They never name the module they end up failing on, so no search starting from the changed file will reach them. A fast pre-commit check built on the same selection logic has the same blind spot.

How to apply:
- Keep an explicit list of cross-cutting audit or invariant tests, for example by tagging them with a marker.
- Always run that list along with the name-selected tests, whatever files changed.
- If the audits are cheap, include them in the pre-commit check.
- Treat 'selected tests pass' as a weaker signal than 'full suite passes'. Never present it as equivalent.

2. Review rounds started without reading CI.
When review rounds are limited, each round costs something. Reviewing a head commit that CI has already failed, or that is still pending, uses up a round on code that cannot merge. Any approval given that way is meaningless.

How to apply:
- Before starting each review round, read the required CI status for the exact commit being reviewed.
- If CI is red, stop and fix the code first.
- If CI is pending, wait.
- Write this check into the review procedure as a hard precondition. Don't leave it to memory.
- Never approve unless the required checks are green on the commit being approved.

3. Implicit contracts discovered only by the full suite.
Some edits carry an obligation that nothing visible at edit time tells you about. For example, adding a call of a certain kind may require a matching entry in a central registry or routing table. The only enforcement is an audit test far from the edited code.

How to apply:
- When you find such a contract, make it visible where the edit happens. Options include:
  - a comment or docstring at the call site or helper
  - a helper that requires the registry key as an argument
  - a lint rule
  - a type or registration check that fails at import or startup
- Make the audit's failure message name the exact registry and the entry that needs to be added.
- Add the contract to the change checklist for that area.

General principle: the authoritative signal is required CI on the exact commit. Local test selection is an optimization, and its blind spots must be covered either by always-run audit tests or by checking CI before any review or approval step.
