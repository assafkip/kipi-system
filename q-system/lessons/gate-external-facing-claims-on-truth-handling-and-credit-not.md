---
id: gate-external-facing-claims-on-truth-handling-and-credit-not
kind: methodology
title: Gate external-facing claims on truth, handling and credit, not just shape
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When producing material for an external audience (press, public reports, partner briefs), automated checks can pass while the content is still wrong. Four failure modes recur and each needs its own control.

1. Shape and numeric checks do not verify truth. A check that every number traces to an evidence row, or that headings, tense and placement are correct, says nothing about a sentence with no number in it (e.g. a blanket statement about how work was done). Treat a clean run of such gates as 'well-formed', never as 'verified'. Add a claim-level review: extract every assertive sentence, including qualitative and absolute ones ('all', 'only', 'never', 'in full', 'per unit'), and require each to cite a specific finding or evidence item, or be removed or softened. Name the check's scope explicitly in its output so nobody reads a pass as broader than it is.

2. Handling restrictions must travel with the data. If evidence records only who supplied an item and not its sharing classification or release status, restricted material becomes indistinguishable from public material once it is pulled into a downstream artifact. Make classification and release status mandatory fields on every evidence item at intake, propagate them into anything derived from it, and have the publication pipeline block on any item that is not cleared for the target audience. Default unknown status to restricted.

3. Derive from primary sources, not from summaries. Building public material from an internal summary compounds distortion: the compression step ('in full', 'every', 'per X') is exactly where claims grow beyond what the evidence supports. Generate external material directly from the underlying findings and evidence, and when a summary is found to have overstated something, correct the summary too and notify anyone who already received it.

4. Make attribution part of the required structure. If credit is not a field in the template, it will be framed by whoever writes the draft and may invert who did what. Capture each party's actual contribution and the agreed voice/framing (who is the author, who is the partner) as explicit inputs, and review the draft against them before release.

Practical rule: an external artifact is releasable only when it passes shape checks AND a claim-to-evidence review AND a handling-status check AND an attribution check against agreed framing.
