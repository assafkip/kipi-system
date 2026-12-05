---
id: fix-gaps-at-the-point-of-issuance-and-bind-approvals-to-thei
kind: pattern
title: Fix Gaps at the Point of Issuance, and Bind Approvals to Their Target
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a safety gate blocks a legitimate action, ask where the gap really is before you patch anything. Gates like this often work in two stages. One stage issues an approval token or receipt. The other stage checks that token when the action happens. If the issuing stage cannot express a case, such as approving only one small field instead of a whole document, the fix belongs in the issuing stage. Do not add a workaround at the checking stage.

Patching the checking stage usually adds a second, weaker path beside the token check. A gate with two ways through is only as strong as the weaker one. These parallel paths also tend to draw repeated review pushback, and changes built on them often end up abandoned. Before writing a new mechanism, search for an existing one that already solved the same shape of problem in a nearby context. Examples include a field-scoped approval option or a per-attribute token. Extend or reuse it so the gate keeps exactly one path.

Second, make every approval state what it is valid for, and make the check confirm it. If the event or hook payload that reaches the gate does not identify the target, the gate cannot tell where the action is landing. That target might be a site, page, account, tenant, or environment. An approval issued for one target will then unlock every target. In practice the risk is directional: approvals issued under the most permissive target's rules end up opening the strictest targets. To fix it, record the target inside the token when it is issued. At check time, read the actual target from a trustworthy source. If the target is unknown or does not match, fail closed.

Checklist:
1. When a gate rejects valid work, find which stage lacks the capability and fix it there.
2. Refuse designs that create a second path through the same gate.
3. Look for an existing scoped mechanism to reuse before building a new one.
4. List the implicit assumptions in the gate's input. If the input does not carry the target identity, treat that as a defect.
5. Scope approvals to a target, verify the match at check time, and deny when the target is unknown.
6. If a change needs several review rounds on the same theme, stop and check whether you are fixing the wrong stage.
