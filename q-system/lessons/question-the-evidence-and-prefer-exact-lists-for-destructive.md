---
id: question-the-evidence-and-prefer-exact-lists-for-destructive
kind: methodology
title: Question the evidence and prefer exact lists for destructive filters
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When building a rule that deletes, archives, or otherwise destroys data based on matching criteria (author, owner, tag, domain, pattern), apply two safeguards.

1. Interrogate the dry-run output, don't just count it. A dry run that prints each match with a tally gives you numbers, not verification. For every high-count or plausible-looking entry, ask actively whether it could belong to something you must keep. Look hardest at entries that only look like test or throwaway values because of their format. Check them against the real sources of identity in your environment, such as your own configured identities, CI or automation accounts, and service users, before you accept them as disposable. A surprisingly large count is a signal to investigate, not a confirmation. Make this check an explicit step, ideally an automated one: cross-reference the candidate list against known-keep identities and fail or warn on any overlap.

2. Match the breadth of a destructive rule to the cost of its errors. Errors are asymmetric. An entry missing from a deletion rule leaves something behind, which is cheap and recoverable. An entry wrongly present destroys work, which is expensive and often unrecoverable. So when a scan has already produced the exact set of values to act on, use that exact list. Do not generalize it into a broader class such as a wildcard, a whole domain, or a prefix pattern. Broad patterns silently pull in future or unseen matches that nobody reviewed. Widen the rule only when an exact list is truly impractical, and then add an explicit exclusion list and a review step.

Rule of thumb: destructive operations default to enumerated allowlists plus a skeptical review of the dry run. Additive or non-destructive operations can tolerate broader patterns.
