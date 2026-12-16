---
id: parse-a-shared-log-format-once-into-a-single-typed-record
kind: pattern
title: Parse a shared log format once into a single typed record
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When several functions each read the same structured text lines (for example, a log entry that holds two timestamps and an optional reference field), they tend to parse those lines independently. Each one grows its own assumptions about field order, optional parts, and date formats. This is an implicit contract: nothing enforces that the parsers agree, so they drift. The symptoms are subtle disagreements between features, edge-case bugs that show up in only one consumer, and repeated review cycles in which reviewers catch the same class of inconsistency again and again.

How to apply:
1. Watch for the trigger. If two or more code paths split, regex-match, or index into the same line format, treat that as a defect in its own right, whether or not it has caused a bug yet.
2. Define one record type that names every field explicitly. Mark optional fields as optional rather than inferring them from position or length.
3. Write a single parse function that converts a raw line into that record. Make it the only place that knows the textual layout. Normalize dates and timezones there, and reject or flag malformed lines there.
4. Change every consumer to take the parsed record, never the raw line. Each consumer then contains only its own decision logic, such as deriving a status or an outcome from fields.
5. Pin the contract with table-driven tests on the parser. Include lines with and without the optional field, boundary dates, and malformed input. Consumer tests should build records directly.
6. When writing or reviewing a change that touches one consumer, check whether the others interpret the same field differently. Fold any remaining ad-hoc parsing into the shared parser in that same change, instead of patching each consumer separately.
7. In retrospectives, if more than one change needed multiple review rounds over the same data shape, look for a missing single source of truth for parsing. Do not treat each round as an isolated mistake.

Payoff: format changes happen in one place, consumers cannot silently disagree, and review effort shifts from re-checking parsing details to checking actual behavior.
