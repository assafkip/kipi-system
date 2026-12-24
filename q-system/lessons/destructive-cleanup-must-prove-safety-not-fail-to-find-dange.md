---
id: destructive-cleanup-must-prove-safety-not-fail-to-find-dange
kind: methodology
title: Destructive cleanup must prove safety, not fail to find danger
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When code deletes or discards state (temporary checkouts, caches, scratch directories, branches) only when every check comes back empty, look at what an empty result actually means.

1. An empty answer to a list of hazard queries means "none of the things I asked about", not "nothing is here". A denylist of known risks (uncommitted changes, ignored files, nested repositories, staged content, special flags) only protects against hazards someone has already thought of. Each review finds one more case and adds one more line, and the next unknown case still loses data. Invert the contract: delete only when a positive proof of safety holds. For example, the full contents are reproducible from a durable source, or have been verified as preserved elsewhere (archived, pushed, snapshotted). When that proof can't be made, leave the item in place and report it, or move it aside instead of destroying it. The same flaw often repeats one level down, for instance a list of which items exist and then a list of which work exists. Treat any enumerate-the-dangers design as suspect wherever it shows up.

2. Never decide identity by comparing path strings. Case-insensitive filesystems, symlinks, relative segments, trailing separators and Unicode normalization all let two different strings name the same location. Before checking whether something is in use, pinned, protected or excluded, canonicalize both sides by resolving to a real path, or compare filesystem identity such as device and inode. If either side can't be resolved, assume it is in use.

3. Run adversarial review early and point it at the right target. For high-risk or large changes, the hostile review ("find every way this loses data") should happen before the change is approved or queued for auto-merge, not as a last round after a general review. A generic reviewer looking at a follow-up fix checks that fix and has no reason to look for new failure modes. Tie the review depth to the risk classification when work begins. Give each round an explicit adversarial goal on the whole behavior, not only the diff. Block merge automation until that round is finished.
