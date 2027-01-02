---
id: refuse-the-construct-not-its-spellings
kind: methodology
title: Refuse the construct, not its spellings
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a guard or filter has to reject a syntactic construct, such as a shell case statement, a quoting form, or a template directive, do not add a pattern for each surface form a reviewer reports. Each spelling-level patch closes one variant and leaves its siblings open. A series of such patches on the same issue means the design is wrong, not that more patches are needed. Change the approach so that a single authority recognizes the construct itself, either by parsing it or by refusing anything that contains the construct's anchor (for example, the introducing keyword). That single check then covers every arm shape at once.

How to apply:
1. Treat a second finding in the same class as a stop signal. If an earlier review or root-cause note already said that a construct has no grammar in your matcher and that every new shape is a bypass, any further fix must work at the construct level. Do not ship another spelling match.
2. Before writing the fix, read the language's actual grammar for the construct. Do not rely on the examples the reviewer gave. List every production that can express it: optional delimiters, alternative bracketings, multi-line forms, whitespace and comment placement, escapes and quoting. A grammar often allows forms that never show up in everyday code, such as an optional leading delimiter on a pattern arm.
3. Build the negative-control test suite from that enumeration, not from the reviewer's list. Cover at least three kinds of sibling for each reported shape: layout siblings (single-line versus multi-line, extra whitespace), syntax siblings (optional or alternative tokens the grammar permits), and nesting or combination siblings.
4. Show that the negative controls can fail. Run them against the unfixed code and confirm that each one leaks. Then run them against the fix and confirm that each one is refused. A test that never failed proves nothing about coverage.
5. When you take a lesson like 'probe the siblings of every reported shape', apply it along every axis (layout, syntax, nesting), not only the first axis that comes to mind.
6. Prefer fail-closed. If the construct cannot be parsed reliably, refuse any input that contains its anchor, and allow exceptions explicitly. Do not try to allowlist safe spellings one by one.
