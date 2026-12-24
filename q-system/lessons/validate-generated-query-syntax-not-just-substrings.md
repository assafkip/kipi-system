---
id: validate-generated-query-syntax-not-just-substrings
kind: methodology
title: Validate generated query syntax, not just substrings
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When code builds query strings (filters, search expressions, DSL fragments), tests that only assert the presence of expected tokens or values can pass on syntactically broken output. A missing closing brace, bracket, or quote leaves every expected term in place, so substring checks stay green while the real backend rejects or misreads the query.

How to prevent it:
1. Parse what you assert on. In tests, run each generated query through a real parser or grammar for its language, or at minimum through a structural validator such as balanced delimiters or a round-trip parse. Then assert on the parsed structure, such as which field is compared to which values, instead of on raw text.
2. Make test doubles strict. Fake transports, mock clients, and fixtures that accept any string hide malformed input. Have them parse or validate incoming queries and fail loudly on invalid syntax, the way the real service would.
3. Add a golden or exact-match check for critical queries. For high-impact paths, compare the full generated query against a known-good canonical form, or check that parse-then-serialize reproduces it.
4. Cover the boundaries. Include cases with zero, one, and many values, plus nested or grouped clauses. Closing-delimiter bugs often appear only in certain branches.
5. Run a contract or integration test against the real engine. At least one test per query family should execute against the actual backend or an emulator, even with an empty dataset, so syntax errors surface before release.
6. Treat a high pass count with suspicion. A large green suite proves nothing about properties no test checks. During review, ask what malformed output each assertion would still accept.

The general rule: tests for any generator of structured text should check well-formedness as well as content, and fakes at system boundaries should be at least as strict as the real system.
