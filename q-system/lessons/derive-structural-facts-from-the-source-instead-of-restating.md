---
id: derive-structural-facts-from-the-source-instead-of-restating
kind: methodology
title: Derive structural facts from the source instead of restating them, and gate review approval on CI
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a change uses up every allowed review round and still cannot merge, because a batch of tests fails in CI. Three separate weaknesses usually combine to cause this.

1. Hand-copied structural facts (implicit contract)
Several tests each keep their own list of something that really belongs to the code under test. A common example is the set of helper files a script loads, which a test must copy into a scratch environment before it can run the script. When the script gains one new dependency, every copied list goes stale together, and nothing catches it until CI.

How to fix it:
- Pick one source of truth. Either compute the list from the script itself (parse its include, source or import lines), or keep it in a single shared fixture that all tests use.
- Add a small consistency test that compares that list against what the code actually loads, and fails with a clear message that names the missing entry.
- During review, treat any duplicated list of the code's internals as a defect.

2. Many consumers that rely on textual patterns (missing test)
Some tools and tests find an important construct by searching source text. Typical examples are policy checks, call-site inventories, metering or usage counts, and routing checks that look for the place where an external service is called. A refactor that changes how the construct is written breaks all of these quietly. Moving the construct into a helper, building it as a string, or assigning it to a variable are typical ways this happens. Some of the broken tools may still report a pass while scanning nothing.

How to fix it:
- Before you change how such a construct is expressed, list every consumer that detects it. Search the codebase for the identifying pattern and for the file names those tools scan.
- Fix the detection in one shared place, or make the construct declare itself (an explicit marker or a registry), so consumers no longer depend on code layout.
- Make scanners fail loudly when they find zero matches or when a file they expect is missing. A scan over nothing must never pass.
- Patching consumers one at a time as each one breaks is a sign you are missing this inventory step. Stop and do the inventory.
- If CI runs only the tests related to the diff, make sure changes to shared helpers or to scanned files trigger every test that depends on them, or run the full suite for such changes. Otherwise a broken consumer can pass.

3. Approvals given without looking at CI (process)
Reviewers read the diff and approve while the required checks are red. Each such approval uses up a limited review round without producing anything to fix.

How to fix it:
- Require the head commit's required checks to be green, or at least looked at and explained, before a reviewer may approve.
- An approval is a statement about the diff. It is not a passing build. Show both separately.
- Before starting a review round, read the CI results and turn every failure into a review finding.

General rule: whenever a test or tool restates or pattern-matches a fact about the code, either derive that fact from the code automatically or add a check that fails when the two disagree.
