---
id: search-related-projects-for-an-existing-fix-before-building-
kind: methodology
title: Search related projects for an existing fix before building one
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Before starting work on a fix, spend a few minutes checking whether someone working on a related project has already tackled the same problem. Search the open and recently merged pull requests, active branches, and issue or ticket trackers of any projects that share your codebase, libraries, or tooling. Use the error message, the name of the affected component, and plain descriptions of the symptom as search terms. If you find prior work, reuse it, review it, or build on it instead of starting from nothing. Coordinate with the original author so the two efforts don't diverge or conflict, and link the efforts together so the next person can find them. This check pays off when projects share code, a common platform, or common tooling, because the same defect tends to show up in more than one place. It is unlikely to help across unrelated systems, so keep the search proportionate and skip it when nothing is shared.
