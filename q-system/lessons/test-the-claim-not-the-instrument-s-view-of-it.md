---
id: test-the-claim-not-the-instrument-s-view-of-it
kind: methodology
title: Test the Claim, Not the Instrument's View of It
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a guard or invariant makes a claim about everything a consumer can observe (e.g. 'the output contains only approved content'), do not verify it solely through a helper that extracts one view of that output. The helper is a lossy instrument: it silently drops channels (metadata, attributes, escaped or nested content, alternate encodings), and any leak through those channels passes your tests unseen. Reviewers will then find the gaps one repro at a time, producing a chain of incremental fixes and repeated review rounds.

How to apply:
1. State the invariant in terms of the real consumer surface, not the test helper. Ask: what can a reader, parser, or downstream system actually see or execute?
2. Enumerate the channels up front before writing guards. List every place data can surface in the output format (body text, structural attributes, nested/quoted values inside attributes, comments, headers, metadata, encoded or escaped forms). Treat this list as the spec for both guards and tests.
3. Identify what your measurement helper ignores. For each channel, check whether the helper you assert through actually reports it. Anything it drops needs a separate assertion against the raw output or a fuller parser.
4. Write adversarial fixtures per channel: inject disallowed content into each channel (including nested and escaped variants) and assert the guard catches it, verified against the raw artifact.
5. Derive guards from the enumerated list, not from incoming bug reports. If a reviewer's repro reveals a new channel, add the channel to the list and sweep for siblings rather than patching only the reported case.

Signal you are in this trap: each review round adds one more narrowly targeted guard, and every fix was prompted by someone else's reproduction rather than your own enumeration.
