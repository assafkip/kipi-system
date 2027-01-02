---
id: verify-the-surface-the-user-actually-sees-not-the-exit-you-c
kind: methodology
title: Verify the Surface the User Actually Sees, Not the Exit You Changed
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a feature fails because what reaches the user is empty, generic, or in the wrong place, the cause is usually not one bug. It is a set of gaps that let several correct-looking changes add up to a broken experience. Apply these practices together.

1. Write the rendering contract down where producers can fail against it.
- For every user-facing view, list exactly which fields it renders. Everything else it ignores.
- Put that list in a schema, a shared type, or a contract test that every writer of the data must pass. A comment or doc that writers never run against does not count.
- A field that is missing, blank, or holding a placeholder should fail validation at write time. It should not render quietly as an empty card.

2. Never assert placeholder or filler values in tests.
- A test that checks for the default or filler string will pass exactly when the output is empty or useless. That inverts the test's purpose.
- Assert on real properties of the content instead: it is present, it is non-trivial, it is specific to the input, and it is not one of a known set of fallback strings.
- Add a negative assertion: the rendered output must not contain known filler tokens.

3. Verify at the user's endpoint, not at the exit you modified.
- When a request mentions something the user will open (a link, a page, a notification), the acceptance check must open that thing and inspect what it shows.
- Proving that a message was sent, a gate passed, or a status flipped does not prove the destination is correct.
- With a chain of fixes for one complaint, define a single end-to-end acceptance check first. Run it after each fix. Many locally verified fixes can still leave the original symptom in place.
- Read the request literally. If someone says "the links", the deliverable is what is behind the links.

4. Check whether a stage that writes a field can actually produce meaningful content for it.
- If a component was designed to skip review or quality steps, list every field it fills. For each one, ask whether it has a step that can produce real content.
- If it cannot, leave the field explicitly empty or null, and make consumers handle that state. Do not fill it with a fallback string.
- Filler that looks like valid data spreads. Downstream stages treat it as real input and pass it on, for example by quoting a placeholder as the reasoning or summary in another channel.

5. Keep outputs routed to their intended surface.
- If content is meant for a page or queue, assert it lands there and not in a side channel such as chat or email.
- Include the routing destination in the end-to-end check.

Quick checklist for any fix touching a user-facing flow:
- Is the view's field contract enforced at write time?
- Do tests fail on placeholders and empty values?
- Did someone open the actual destination the user sees?
- Can every producer genuinely generate each field it writes?
- Does the output land on the intended surface?
