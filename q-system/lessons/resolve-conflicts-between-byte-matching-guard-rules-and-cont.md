---
id: resolve-conflicts-between-byte-matching-guard-rules-and-cont
kind: methodology
title: Resolve conflicts between byte-matching guard rules and content that must contain the guarded token
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a change keeps cycling through review without converging. Each fix (renaming the token, escaping it, assembling it at runtime from fragments) clears one objection but introduces another: the gate still fires, the content no longer carries its real meaning, or the obfuscation becomes its own defect. This oscillation is a sign that the problem is a structural conflict between two implicit contracts, not a lack of cleverness.

Root pattern: an automated guard (lint, secret scan, forbidden-term check, separation check) matches raw bytes in files. Separately, some artifact legitimately needs that exact token, for example documentation, a proposal, a test fixture, or a rule definition that describes the forbidden thing. A constraint such as 'do not widen the guard's exclusions' then makes the two requirements mutually exclusive. Workarounds that hide the token from the matcher only move the defect around.

How to handle it:
1. Detect early. If two consecutive review rounds each trade one defect for a new one on the same token, stop iterating on encodings. Name the conflict explicitly: 'Guard G matches bytes B; artifact A must contain B; constraint C forbids exempting A.'
2. Escalate the contract conflict, not the patch. Bring the person who owns the constraint a short decision memo listing the options and the cost of each. Typical options are:
   (a) a narrow, explicit, reviewed exemption for that single artifact or a marked region, with a comment explaining why;
   (b) moving the artifact somewhere the guard is intentionally not meant to cover, such as a design-docs area or an out-of-tree location;
   (c) changing the guard to match semantically (for example only in code or config contexts, or using an allowlist annotation) instead of matching raw bytes;
   (d) dropping the requirement that the artifact contain the literal token.
3. Prefer an explicit, auditable exception over silent evasion. Splitting, escaping, or concatenating a string to dodge a byte scanner defeats the guard's intent and confuses future readers. A visible, scoped exemption keeps the guard honest.
4. Clarify the constraint's intent. 'Do not widen exclusions' usually means 'do not create broad blind spots.' A single-file or single-line exemption with justification often satisfies that intent. Confirm this rather than assuming either reading.
5. Record the resolution in the guard's own documentation, so the next artifact that must mention the forbidden token has a sanctioned path.

Prevention: when you design byte-matching guards, ship an inline suppression mechanism that requires a reason, plus a documented process for meta-artifacts (docs, rule definitions, fixtures) that must reference what the guard forbids. When you set a review constraint, state the intent behind it so implementers can tell a scoped exception apart from a forbidden widening.

Review-loop heuristic: a hard cap on review rounds is a useful signal. Reaching it on a small change usually means requirements conflict, so switch from fixing code to resolving requirements.
