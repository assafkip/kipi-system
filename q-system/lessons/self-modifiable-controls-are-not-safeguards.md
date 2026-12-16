---
id: self-modifiable-controls-are-not-safeguards
kind: pattern
title: Self-modifiable controls are not safeguards
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

A limit or guardrail that the governed actor can change on its own is not enforced. It is only a suggestion. This applies to automated agents and also to scripts or services that run with broad permissions. Examples are iteration caps, review-round limits, budget ceilings, and approval toggles.

How to apply:
1. List every control meant to constrain an automated actor. For each one, ask: can this actor change the setting through the same access it uses for normal work, such as a shell, a config write, an environment variable, or an API call? If yes, the control is unenforced.
2. Move the authority to override outside the actor's reach. Use one or both of these:
   - Separation of duties: the actor may only request an override. A different identity or run must approve it, and the requester must never approve its own request.
   - Locked storage: keep the setting in a location the actor cannot write to. Options include read-only mounts, files owned by another principal, protected branches, or a service that checks the caller's identity.
3. Record every override as an auditable grant. Each grant should state who requested it, who approved it, the scope, the reason, and an expiry. Prefer narrow, time-boxed grants over permanent changes to the setting.
4. Apply the same test to the grant mechanism itself. If the actor can write or edit the grant record directly, it can forge an approval and the gap is still open. Protect grant records with write access only for the approver, append-only or tamper-evident storage, or approver signatures that are checked at enforcement time.
5. Enforce at the point of use. The component that applies the limit should check for a valid, approved, unexpired grant. It should not trust a flag the actor could have set.

Rule of thumb: a safeguard is real only if the party it constrains cannot unilaterally disable it, whether through the setting or through the records that authorize exceptions.
