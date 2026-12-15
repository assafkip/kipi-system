---
id: a-value-compared-to-its-own-source-proves-only-self-agreement
kind: pattern
title: A value compared to its own source proves only that the code agrees with itself
date: 2026-08-20
---

An assertion that reads a value out of the code under test and compares it to the same code's definition of that value cannot fail. It reads like a check on the value, and it is a check on nothing: change the definition and both sides move together. The same failure wears a second costume — asserting the *shape* of a thing (a key is present, a type name matches) when the property that matters is the *value* (which target, which id, which literal).

Three occurrences in one issue, all in the file whose gate is a single assertion.

`assert inbox.PARENT_ID == crm.ASK_PARENT`, where `PARENT_ID = crm.ASK_PARENT` one screen up. Repointing `ASK_PARENT` at any other page keeps it green while the database is created under a foreign parent — and this was the issue's `bypass_check`, the one assertion the gate runs. `CONFIG_KEY` and `DB_TITLE` had the same shape: a rename stays green while `resolve_db` finds nothing and creates a duplicate database on every run, stranding everything already written to the first.

The shape-not-value costume, same issue: `assert "relation" in INBOX_PROPS["Client"]`. True of `{"relation": {}}`, which the live API rejects outright — `data_source_id should be defined`. The suite was green and the very first real call 400d. Later in the same file, an idempotence check matched a property by NAME only, so a relation pointing at the *wrong* database reported "already fine" forever.

The reason it keeps happening is that the self-referential assertion is the one that is easy to write. You have the constant in scope. Naming the literal feels like duplication, and duplication feels like a smell — but here the duplication IS the test: the second copy is what makes disagreement possible.

How to apply:

1. Assert the LITERAL, or assert against an artifact the code did not produce. `assert PARENT_ID == "321bf98c-..."`, not `== crm.ASK_PARENT`. If writing the literal feels redundant, that is the feeling of the test becoming able to fail.
2. Ask what the consumer actually rejects, and assert that. The API rejects a relation with no target, so assert the target. `resolve_db` matches a title exactly and reads an id from a specific config key, so assert both strings and assert the key exists in the config file.
3. Build fixtures from PRODUCERS, not from your own understanding of the producer. A decoder tested against dicts hand-built from the same assumptions the decoder encodes will agree with itself perfectly. Capture a real response and test against that.
4. The diagnostic: for each assertion, name the one-line edit to the production code that should turn it red. If the edit moves both sides of the comparison, there is no test there.

The same family reaches the VERIFICATION layer, where it is easier to miss because the tool feels rigorous. Mutation-testing a fix by string-replacing a line that appears twice in the file silently mutated the *other* occurrence: `assert_parent_allowed` was killed inside `ensure_client_relation` while the copy inside `adopt_recorded_db` — the one under test — was never touched. A test went red, the mutant was recorded as dead, and the assertion that mattered was still unpinned. A kill that reads as a pass is the same self-agreement failure one layer up: the harness confirmed that *something* broke, not that the thing under test was covered.

So: assert the mutant landed where you aimed it. Count the occurrences before replacing, resolve which function each one lives in, and check that the test which went red is the test that names the behaviour you mutated. A mutation harness that cannot say *where* it mutated is reporting agreement with itself.

Related: `a-check-must-be-able-to-fail-for-the-reason-you-care-abou` (the general form) and `the-mode-production-runs-in-is-the-mode-nothing-tests` (the sibling, where the copy verified is faithful but the invocation mode is not).
