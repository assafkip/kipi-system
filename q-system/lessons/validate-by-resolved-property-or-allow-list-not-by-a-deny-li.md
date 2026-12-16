---
id: validate-by-resolved-property-or-allow-list-not-by-a-deny-li
kind: pattern
title: Validate by resolved property or allow list, not by a deny list of spellings
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a check exists to keep some input inside a safe boundary (for example, evidence references must point inside the repository, or a test fixture must contain only inert data), do not write it as a list of forbidden spellings or forbidden constructs. A deny list only blocks the forms you have already thought of. Each review or attack round then finds one more equivalent form, you close that one, and the loop repeats. This shows up as review cycles that never converge, where every round reports a new variant of the same escape.

How to apply:
1. State the invariant as a property of the final, resolved thing, not of how it is written. For paths, that means resolving the path completely (home-directory expansion, relative segments, symlinks, environment variables) and then checking that the result sits under the allowed root. Don't pattern-match on characters like '~' or '..'.
2. When the input is code or an expression and the goal is that it stays inert, use an allow list of permitted constructs, such as plain literals and access to one approved namespace. Reject everything else. Banning dangerous calls one by one doesn't work, because there are always more routes to the same capability, such as file opening, module registries, reflection, or dynamic import.
3. Prefer parsing over string inspection. Walk a parsed structure and accept only node types and names from the allow list.
4. Add tests that try several different spellings of the same escape. If adding a new spelling would require a code change, the check is still a deny list.

Review heuristic: if a second review round finds a new variant of the same issue the first round fixed, stop patching individual cases. Rewrite the check around the underlying property or an allow list before the next round.
