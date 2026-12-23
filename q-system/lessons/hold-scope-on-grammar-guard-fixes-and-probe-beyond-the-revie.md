---
id: hold-scope-on-grammar-guard-fixes-and-probe-beyond-the-revie
kind: methodology
title: Hold scope on grammar-guard fixes and probe beyond the reviewer's examples
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a fix adds a heuristic guard over a structured language (shell commands, query strings, templates), and review keeps finding new syntactic shapes that slip past it, treat that as a signal about the approach. More patches will not close it.

1. Keep the change pinned to the acceptance criteria. If a reviewer mentions a construct next to the one you were asked to handle, do not add support for it as a side fix. First ask whether the construct is a new semantic class. For example, it might bind names or values that later parts act on, which your guard cannot track. A construct like that is not a keyword to strip or allow. Supporting it means modelling a new class, and that belongs in its own scoped change. If it is out of scope, reject it conservatively.

2. Watch for the special-case spiral. If each review round patches one shape of a feature and the next round finds two more, the guard is missing a real parser or a single authority for that grammar. Stop patching. Either reject the whole feature, or replace the special cases with one component that understands the grammar, such as a real tokenizer or parser.

3. Verify a fix beyond the shapes the reviewer named. Tests that pin only the reported examples prove little. For every fix, list the variants the grammar allows and probe them: multi-line forms, alternate separators, nesting, whitespace and quoting variants, and empty or degenerate cases. Check how your own splitting and tokenizing logic treats each one. A form that is common in real use but absent from the report is the most likely next gap.

4. Apply negative controls on every path, not just the risky-looking one. If you habitually write 'this must be rejected' tests for write or mutation paths, write them for read or inspection paths too. A bypass is a bypass in either direction.

5. Respect review-round caps as a stop signal. Before the final round, reassess scope. Drop speculative additions, ship the minimal correct subset that rejects anything unsupported, and file the broader grammar support as follow-up work.
