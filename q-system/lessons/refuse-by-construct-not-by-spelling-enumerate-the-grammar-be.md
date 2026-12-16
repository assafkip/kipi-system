---
id: refuse-by-construct-not-by-spelling-enumerate-the-grammar-be
kind: methodology
title: Refuse by construct, not by spelling: enumerate the grammar before patching a bypass class
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a reviewer reports a bypass in a parser, filter, sanitizer, or policy check, the obvious fix is to match the exact form they showed you. That fix is usually wrong if the bypass belongs to a class of syntactic variants. Each spelling-level patch closes one form and leaves the siblings open. Review then turns into whack-a-mole, and the change can hit any review-round limit without converging.

How to apply:

1. Classify before you patch. Ask whether the reported input is one instance of a construct that the language or format allows to be written several ways. If a previous incident already named this class, treat that as a hard constraint: the new fix must not be another spelling match.

2. Key the refusal on the construct, not on the token. If you cannot fully parse the construct, detect its presence by a robust signal, such as the introducing keyword or structural marker. Then refuse or escalate the whole construct. Do not try to match each arm, branch, or item form. One authority that says "this construct is unsupported here" beats N patterns that say "this particular way of writing it is blocked".

3. Enumerate variants from the specification, not from the bug report. Open the actual grammar or reference for the construct and list every production. Include optional delimiters, alternative bracketings, multi-line versus single-line layouts, whitespace and comment placement, escaping and quoting, and nesting. The reviewer's examples are a lower bound, not the set.

4. Probe siblings on every axis. A past lesson to "test the siblings of each reported shape" is easy to apply along only one dimension, such as layout, and miss another, such as optional syntax. Write down the axes explicitly, including syntax, layout, encoding, and nesting. Generate at least one case per axis.

5. Build negative controls from the enumerated list. Add tests for every grammar-derived variant. Confirm each test fails against the pre-fix code, which proves it can detect the leak. Confirm each test passes after the fix. A test suite that only pins the reviewer's shapes proves the fix handles the reviewer, not the class.

6. Use a stop rule. If you are about to write a second spelling-level patch for the same class, stop. Redesign the check at the construct level before the next review round.
