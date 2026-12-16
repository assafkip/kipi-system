---
id: hold-grammar-parsing-guards-to-acceptance-scope-and-probe-be
kind: methodology
title: Hold Grammar-Parsing Guards to Acceptance Scope and Probe Beyond Reviewer Examples
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change adds a heuristic guard that recognizes fragments of a structured language (shell, SQL, templates) without a real parser, every newly supported construct becomes a growing list of special cases. Each patch tends to expose the next gap, and review rounds keep turning up new shapes in code the change itself introduced.

1. Hold scope to the acceptance criteria. Before adding support for a construct, check whether the acceptance criteria require it. A reviewer mentioning a construct next to a required one is not a request to support it. If it is not required, reject or defer it explicitly. Do not quietly extend coverage.

2. Classify before you support. Ask whether the construct is a token you can strip or normalize, or a new semantic class. A new class is one that binds names, introduces scopes, or makes later behavior depend on earlier values your matcher cannot track. If your approach cannot model what the construct means, every arm or variant will need its own patch. That is a signal to stop, not to patch.

3. Recognize the many-patches smell. If a second fix to the same construct is needed, treat that as evidence the guard lacks a single authority, meaning real grammar knowledge. The options are: use an actual parser or library, narrow the guard to fail closed on anything it does not understand, or drop the construct from scope. Do not add a third special case.

4. Verify fixes beyond the reviewer's examples. When a reviewer names specific failing shapes, write tests for those shapes, then generate variants yourself:
   - multi-line forms, especially if your splitter breaks on newlines
   - nesting
   - alternate separators
   - whitespace and quoting differences
   - the most common real-world form of the construct, which may differ from the one in the review comment

5. Apply negative controls symmetrically. If you routinely probe adversarial variants for one category of operation (for example, writes), apply the same habit to every category the guard covers (for example, reads). Gaps cluster where the habit was not applied.

6. Set a stopping rule for review loops. If each round finds a new shape in newly added code, pause. Reassess the design or scope before submitting another patch.
