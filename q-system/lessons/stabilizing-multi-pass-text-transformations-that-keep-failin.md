---
id: stabilizing-multi-pass-text-transformations-that-keep-failin
kind: methodology
title: Stabilizing Multi-Pass Text Transformations That Keep Failing Review
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a text-rewriting component (redaction, sanitization, normalization, auto-linking) built from several pattern-matching passes keeps bouncing in review. Each round fixes the last finding and a new one appears. That usually points to three structural gaps, not to careless fixes.

1. Make the passes share span ownership instead of chaining them blindly.
When independent passes run in sequence over the same string, a later pass cannot see what an earlier pass meant to match. A narrow pattern can consume part of a span that a broader pattern would have handled whole. No pass can then tell that it fragmented something. Every threshold or ordering tweak changes which pass wins on which span, so each fix is effectively a new, unmeasured system.
How:
- Run all matchers first and collect candidate spans with a type and a priority.
- Resolve overlaps in one place using explicit rules, such as longest span wins, or compound entities beat their components.
- Apply replacements in a single final pass.
- Treat any span already claimed as off-limits to every other matcher.
- Write one test per overlap rule, such as a compound entity next to its own sub-parts.

2. Turn the tradeoff into numbers measured on real data, inside the build loop.
These components trade two failure modes. One is under-matching, which leaks what should be removed. The other is over-matching, which corrupts legitimate text. If the only measurement lives in a reviewer's ad-hoc scripts, every round is a guess checked by someone else.
How:
- Assemble a representative sample of real production-shaped inputs, sanitized as needed.
- Label the sample once.
- Compute two metrics on every run: items missed, and tokens wrongly altered.
- Report both in CI next to the tests.
- Set explicit thresholds for each metric.
- Require every change to state its effect on both numbers.
- Run the measurement locally before requesting review, so the author iterates in minutes rather than across review rounds.

3. Derive fixtures from what producers actually emit, not from the author's mental model of each pattern.
Author-written fixtures tend to exercise the shape the author had in mind. Examples are a target mid-sentence, a field as a plain string, or a value in canonical case. Real producers emit other shapes: targets at line start, structured or nested values instead of strings, bare or oddly cased tokens embedded in free prose. When each review round's first finding is a shape the fixtures avoided, the fixtures are encoding an implicit contract that nobody verified.
How:
- Inventory every upstream producer.
- Sample its real output.
- Enumerate the distinct shapes it emits: position in line, casing, data type, surrounding punctuation, and structured versus flat.
- Add at least one fixture per shape.
- Make the inventory a reviewed artifact, so adding a new producer forces new fixtures.

Process signal: if the same component fails review three or more times with a different finding each time, stop patching. Check for these three gaps (uncoordinated passes, no metric on real data, synthetic-only fixtures) before writing the next fix.
