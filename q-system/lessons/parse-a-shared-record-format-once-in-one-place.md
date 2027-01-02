---
id: parse-a-shared-record-format-once-in-one-place
kind: pattern
title: Parse a shared record format once, in one place
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When several consumers read the same structured line or record (for example, a log entry carrying multiple timestamps and an optional reference field), each one tends to write its own ad-hoc parser. Every consumer then makes its own assumptions about field order, which fields are optional, and how a missing value is represented. That is an implicit contract. Because nobody owns it, the consumers drift apart. Each change to the format, or each new edge case, has to be found and fixed separately in each parser. Reviewers end up catching the same inconsistency again and again, so review cycles multiply.

How to apply:
1. Watch for the signal: two or more functions independently split, regex-match, or index into the same line format. Repeated review rounds about parsing edge cases in different consumers of that format are another sign.
2. Define one explicit typed record for the format, such as a dataclass or struct. Name every field, and mark optional fields as optional rather than leaving them as possibly-absent positions.
3. Write a single parse function that turns raw input into that record. Make it reject or flag malformed input explicitly instead of silently returning partial data.
4. Refactor every consumer to call the shared parser and work only with the typed record. Consumers should never touch the raw text.
5. Put the format's edge cases in the shared parser's tests: missing optional field, extra fields, both dates present, one date absent. Consumers then inherit that coverage automatically.
6. When the format evolves, change the record and the parser together. Let the type system or tests surface every consumer that needs updating.
7. During review, treat a new hand-rolled parse of an existing shared format as a defect to redirect to the shared parser, not as a style nit.

Payoff: one place defines the contract, edge cases are fixed once, and review effort goes to behavior instead of re-auditing duplicated parsing logic.
