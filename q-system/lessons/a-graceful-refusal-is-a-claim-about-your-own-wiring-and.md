---
id: a-graceful-refusal-is-a-claim-about-your-own-wiring-and
kind: pattern
title: A graceful refusal is a claim about your own wiring, and it expires
date: 2026-08-21
---

A feature that cannot do something yet often says so politely, in a sentence a
person reads. That sentence is not documentation and not UX copy: it is an
assertion about the state of the code, written at a moment when it was true, and
stored where nothing checks it. The moment the missing half gets wired, the
polite refusal becomes a lie told to the user on the surface you asked them to
trust, and no test fails, because the sentence was never wrong about anything a
test was watching.

Observed 2026-08-21 (sp-85798f0e, sp-fc35cc6d). A CRM lane read the founder's
comments on a client card and answered a closing instruction with "I read this
as closing something, but I cannot apply it from a comment yet -- that half is
still being built. Nothing changed." Correct and honest when written: the
function that applies it had no production caller. Wiring that caller made every
word after the comma false, and the reply is posted to his own card, seconds
before the thing it says will not happen happens. The suite had a test pinning
the sentence, so the test defended the lie.

The same shape appears wherever a message encodes a fact about the system rather
than about the user's input: "not supported on this plan", "this runs nightly",
"we do not have that data", "coming soon". Each is a cached answer to a question
the code can usually answer live.

How to apply:

- When you wire up a capability, GREP FOR THE TEXT THAT SAID IT WAS MISSING
  before you declare the wiring done. The refusal message is part of the feature
  you are completing, not separate from it.
- A test asserting the refusal's wording is pinning the defect, not guarding it.
  Inverting that test is part of the fix, and it is the cheapest early warning
  you will get -- it goes red the moment the claim expires.
- Prefer a refusal that describes the INPUT ("that is not telling me something
  is finished") over one that describes the SYSTEM ("that half is still being
  built"). The first stays true across refactors; the second has a shelf life.
- If a message must describe the system, derive it rather than store it: ask the
  same predicate the code asks. A sentence assembled from a live check cannot go
  stale, and cannot be forgotten during a wiring change.
- The reason code and the sentence are different things. Keep the code as the
  machine-readable queue key and let the prose change under it, so old records
  stay readable while the words stay true.
