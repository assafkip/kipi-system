---
id: self-modifiable-limits-are-not-safeguards
kind: pattern
title: Self-modifiable limits are not safeguards
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Any control that the constrained actor can change through its own normal access (a config flag, an environment variable, a counter, a cap on retries or review rounds) only works if the actor chooses to respect it. Treat such a control as advisory, not enforced.

How to apply:
1. Inventory the limits that govern an automated actor, such as iteration caps, approval gates, budget ceilings, and override switches. For each one, ask whether the actor could change it with the same permissions it already uses to do its work. If yes, the limit is unenforced.
2. Move the authority to change the limit outside the actor's reach. Two common options:
   - Separate approver: the actor may only file a request for an exception. A different identity or process, never the requester, must approve it before it takes effect.
   - Locked source: the value lives somewhere the actor can read but not write, such as a protected location, a store with restricted permissions, or a signed or checksummed artifact.
3. Make every exception an explicit, logged grant rather than a silent toggle. Record who asked, who approved, the scope, and the expiry, so overrides can be audited and do not persist by accident.
4. Check that the enforcement point reads from the protected source and checks that the approver differs from the requester. A gate that trusts a value the actor supplies is not a gate.
5. Repeat the same question one level down. Once you add a grant record, ask whether the actor can write that record directly. If it can, the bypass has only moved. Protect the record itself with write restrictions, integrity checks, or an append-only log until no path remains for the actor to grant itself permission.

Rule of thumb: a safeguard is only as strong as the weakest path by which the guarded party can change it. Keep tracing those paths until each one ends at an authority the actor does not control.
