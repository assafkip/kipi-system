---
id: enumerate-every-reader-before-changing-shared-state-and-test
kind: methodology
title: Enumerate every reader before changing shared state, and test hard cases past the handover
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two habits prevent repeated review rejections when modifying shared state and multi-step escalation logic.

1. List all readers of a piece of state before changing how it is written. Shared records often have more than one consumer, each interpreting the data for a different purpose (for example, one asks 'did progress happen?' while another asks 'has this run finished?'). Before altering the shape, timing, or meaning of what gets written, search for every read site and open each one. Do not stop at the consumer you already had in mind; if a search result names another reader, treat that as a required read, not background noise. For each reader, write down the implicit contract it relies on (which fields, which values signal which condition) and confirm the change preserves it or update that reader deliberately. Include this reader list in the change description so reviewers can verify coverage.

2. Test difficult cases through to their actual resolution, not just to the first transition. In staged or escalating logic (retries, fallback tiers, multi-rung ladders), a test that asserts 'the first stage was entered' only proves the handoff occurred. Failures frequently live in the gap between one stage and the next: the process may stall, terminate early, or mis-signal completion after the first step. For each hard or unsolved scenario, drive the test until the case is either resolved or reaches its intended terminal state, and assert on what happens at every boundary crossed along the way. A check that ends at a handover does not demonstrate that the next stage actually picks the case up.

Quick checklist before requesting review: Have I opened every reader of the state I changed? Does each hard-case test run to a terminal outcome rather than stopping at the first transition?
