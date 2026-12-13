---
id: treat-review-fix-folds-as-new-design-recon-them-census-scope
kind: methodology
title: Treat review-fix folds as new design: recon them, census scope backward, keep one writer per fact
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a design doc or change goes through multiple review rounds and each round keeps finding new defects, the defects are often in the text written to address the previous round's findings. Three habits stop that cycle.

1. A fold is new design. Give it the same recon as the first draft.
- Authors usually verify the first draft against the code it cites. Fixes written in response to review comments often skip that step. They get transcribed from the reviewer's proposal instead of checked against the system they touch.
- Before you fold in a reviewer's suggestion, open the code, config, schema or data source that the new text makes claims about. This matters most for any limit, bound, size, format or shape. Find where the value actually comes from (the serializer, the row shape, the producer's code path) and confirm that the system holds the bound you are writing down.
- A delta review reads only the newly changed text, so it will keep finding defects in each fold. Capping the number of rounds stops the loop, but it does not fix it. The fix is verification before the fold.
- Diagnostic: classify each review finding by which round's text introduced it. If most findings in round N are about text written in round N-1, your folds are not being verified.

2. Derive scope backward as well as forward.
- A list of files a change will edit, written forward, misses the tests and consumers that assert on what you edit.
- For every artifact the change touches, search for tests, fixtures, snapshots and checks that reference it, and add them to scope.
- When a reviewer names some missed dependencies, treat the list as a sample of a class. Run the full census yourself. Do not add only the named items.
- Also check the reverse: for every test file listed in scope, confirm that a required check actually runs it. A listed test that nothing executes gives false confidence.

3. Give each fact exactly one writer.
- If the same fact is written in two places, such as narrative prose and a machine-readable manifest or spec, each produced or edited separately, an edit to one will drift from the other.
- Generate one from the other, or make one canonical and reference it from the other. Where neither is possible, add a consistency check that fails when the two disagree.
- Watch for a rising count of internal-contradiction findings across rounds. It signals two writers for one fact.

Process summary: per round, (a) verify every fold against its real sources before submitting, (b) recompute scope with a backward dependency search, not from the reviewer's list, (c) run the consistency check between duplicated representations, and (d) tag findings by originating round so you can tell whether the process is converging.
