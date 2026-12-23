---
id: run-a-census-of-repeated-narrow-fixes-before-fixing-anything
kind: methodology
title: Run a census of repeated narrow fixes before fixing anything holistically
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When the same kinds of problems keep getting small patches and keep slowing work down, first build a census of them before you write any fix. Keep the census separate from the fixes.

1. Define what counts as a class before you start. A class is one underlying problem that slows work, received two or more fixes, and came back after those fixes. With a fixed definition, you can't inflate the list with one-off bugs or quietly merge unrelated problems.

2. Keep the census separate from root cause analysis. The census document lists the classes, gives a short suspected cause for each, and sets the order you will tackle them in. It changes no code and no tickets. Each class later gets its own full RCA in your normal format. If your tooling checks RCA formatting, mark the census as exempt on purpose and explain why, so the exemption doesn't look like an oversight.

3. Check that the holistic fix doesn't already exist. Before designing anything, search for an existing tracker, ledger, watcher or template that already does the job. Record the nearest existing piece even if it falls short. You may be able to extend it instead of building something new.

4. Give every search a control, so a zero result means something. Run the same query with a term you know should match, and confirm it does. Only then trust a zero for the term you care about. Write down what the search actually covers. For example, a commit-message search says nothing about code, documentation or comments, so run a second, different search, such as a full-text search of the source tree, before you conclude something is absent.

5. Label measured facts and inferred facts differently. Note the source of every data point: something you read directly, or something summarized from an earlier sweep. Explicitly mark every conclusion you didn't measure as inferred. Then whoever does the RCAs knows which claims to verify first.

6. Fix the reference conventions at the top: time zone, abbreviations for the different repositories or systems, and the date range covered. This keeps entries short and unambiguous.

7. Record the mandate. Note who asked for the effort, when, and the exact scope: find every class, do a full RCA for each, fix each one holistically, and check for prior art first. That way later scope creep or scope cuts are visible.

The result is a ranked, evidence-tagged list of recurring problem classes. Each class can then go through its own RCA and holistic fix, and you won't rebuild something that already exists or treat an untested search as proof that nothing does.
