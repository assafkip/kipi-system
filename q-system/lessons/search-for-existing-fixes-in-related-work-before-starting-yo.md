---
id: search-for-existing-fixes-in-related-work-before-starting-yo
kind: methodology
title: Search for existing fixes in related work before starting your own
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Before you begin a fix, check whether someone in another active effort that shares the same codebase or tooling has already started or finished it. Search their branches, open and recently merged pull requests, and issue or ticket trackers. Use keywords that describe the symptom, the affected component, and likely error messages. If you find an existing attempt, reuse it, review it, or contribute to it instead of building a parallel version. This avoids duplicate effort and conflicting implementations, and it often surfaces context or edge cases the other team already ran into. Keep the search short, a few minutes, so it stays cheap compared to writing the fix. Limit: this only pays off when the other work shares your code, libraries, or tooling. Searching unrelated systems is unlikely to turn up a reusable fix.
