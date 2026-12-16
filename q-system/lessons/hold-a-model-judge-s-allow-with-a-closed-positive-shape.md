---
id: hold-a-model-judge-s-allow-with-a-closed-positive-shape
kind: pattern
title: Hold a model judge's ALLOW with a closed positive shape
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

When a model judges an action against free-text rules and can say "allow", hold that allow in code with one closed positive shape, for example a quoted rule line that must read exactly "<actor> may run <exactly what runs>". Anything else is unsure and goes to the owner.

Why: three cheaper post-checks each failed in review. A names-every-word check allowed a destructive command hidden in a longer line. A negation word list was beaten four ways (an apostrophe variant, "mustn't", "avoid", "off limits"). A condition word list missed purpose clauses. Bullets under a "never do these" heading read as yeses. A closed positive shape has no list to miss.

How to apply: hold the quote to the rule line verbatim; run the judge in a scrubbed, tool-less environment; read rules only from a file the trusted owner writes, never a file a bot's PR can edit; mutation-test each guard.
