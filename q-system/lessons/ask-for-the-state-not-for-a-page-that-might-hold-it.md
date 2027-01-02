---
id: ask-for-the-state-not-for-a-page-that-might-hold-it
kind: methodology
title: Ask for the state, not for a page that might hold it
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a report makes a claim about the whole of something ("everything is green", "nothing is stuck", "all items are processed"), check that the query behind it actually asks about the whole. A common defect is asking a paginated or limited source for "the most recent N records" and then treating the result as complete. This holds only while the page happens to contain every relevant item. In a busy or growing system, one noisy category can fill the page and push the others out. The report then turns silently wrong, not visibly wrong.

How to avoid it:

1. Phrase the question as the state you report. If the claim is "the latest result for each category", query per category, or use an endpoint that returns the latest state directly. Do not take a recent-activity window and infer from it.

2. Audit every limit, not just the one that failed. List every page size, cap, timeout, truncation and default filter in the code path. For each one, decide whether the result is guaranteed complete. If not, the code must detect the truncation and say so in its output ("partial: N of M checked"). It must never report a confident verdict over an incomplete read.

3. Don't repair only the instance that was named. When a fix is "add another page" or "add a special query for the known-bad case", you have made the window bigger, not changed the question. Unknown cases outside the window are still invisible. Before closing a fix, ask whether it still breaks under the same pattern at a larger scale.

4. Derive tests from the promise, not from the incident. Write a test that states the guarantee: "a failing item that nobody knew about, sitting beyond the first page, is still reported." A regression test that only replays the observed failure is not enough.

5. Make test fakes honor limits. A fake data source that ignores page size, limit or cursor parameters returns everything. Then no test can expose a truncation bug. Fakes should enforce the same limits as the real service, and tests should include data sets larger than one page.

6. Surface incompleteness to the reader. Any summary built from bounded reads should carry its coverage. That way a downstream reader can tell "verified healthy" from "nothing bad seen in what was fetched".
