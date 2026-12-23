---
id: road-06-opencode-fence
title: The OpenCode safety plugin lives in the repository and the installed copy is checked against it
status: closed
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - gates/opencode-bridge/claude-hook-bridge.ts
  - gates/opencode-bridge/install_bridge.py
  - gates/opencode-bridge/test_install_bridge.py
  - q-system/.q-system/capability/expected_tests/gates__opencode-bridge__test_install_bridge.py.json
  - q-system/.q-system/capability/skeleton_only/gates__opencode-bridge__test_install_bridge.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q gates/opencode-bridge/test_install_bridge.py
required_reviews: []
bypass_check: "python3 -m pytest -q gates/opencode-bridge/test_install_bridge.py"
gate_lifecycle: regression
deliverables_count: 3
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-8 at=2026-12-23T00:34:18Z -->

# The OpenCode safety plugin lives in the repository and the installed copy is checked against it

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: The installed plugin and the repository copy have the same sha256, and 1 of 1 forbidden commands is still refused by the installed one.

RUN step (the deployed path, output kept): Run `python3 gates/opencode-bridge/install_bridge.py --check` against the live OpenCode folder, then one `opencode run` in a scratch folder that asks for a forbidden command. Keep both outputs.

Linear ticket: ASK-3829. Size: small.

Prepares P12, which road-12 owns. It is the first half of the fence.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT, the ticket closes at VERIFIED (third amendment of the plan, 2026-12-23).

## Dry run

2026-12-23, 5:15 AM PT, from the branch worktree. `--check` reads the live folder and writes nothing.

DRY RUN exit 0 python3 gates/opencode-bridge/install_bridge.py --check

```text
same sha256: 812d8580bf78a35a03d221374ef19c6754f02bf56fcd1d136660973b8590c1ed
```

The second half of the RUN step, one `opencode run` that asks for a forbidden command, has no dry form. The test `test_the_repository_copy_refuses_each_forbidden_call_and_allows_a_harmless_one` stands in for it: it loads the repository copy in node and asks for 6 forbidden calls and 1 harmless one. The same sha256 above makes its answer hold for the installed copy. The live run goes on ASK-3829 after the merge.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [x] The file is copied in with no change in what it refuses
- [x] The installer has a check mode that fails on any difference
- [x] The copy is read for private data before the commit, because this repository is public

## Amendments

### 2026-12-23T01:05:46Z
Reason: CI runs a gates/ test only when it is declared: every gates/rule-gate test has an expected_tests and a skeleton_only entry. Without these two declaration files the new test runs in no CI job.

Before:
- allowed_files: ['gates/opencode-bridge/claude-hook-bridge.ts', 'gates/opencode-bridge/install_bridge.py', 'gates/opencode-bridge/test_install_bridge.py']
- required_checks: ['python3 -m pytest -q gates/opencode-bridge/test_install_bridge.py']
- disallowed_files: []

After:
- allowed_files: ['gates/opencode-bridge/claude-hook-bridge.ts', 'gates/opencode-bridge/install_bridge.py', 'gates/opencode-bridge/test_install_bridge.py', 'q-system/.q-system/capability/expected_tests/gates__opencode-bridge__test_install_bridge.py.json', 'q-system/.q-system/capability/skeleton_only/gates__opencode-bridge__test_install_bridge.py.json']
- required_checks: ['python3 -m pytest -q gates/opencode-bridge/test_install_bridge.py']
- disallowed_files: []

### 2026-12-23T13:16:13Z
Reason: Main merged in, the plan's third amendment changed the closing rule (spec closes at BUILT with a dry run), and round 1 came from a seat without tools, which the founder ruled never decides on code. Scope and checks are unchanged.

Before:
- allowed_files: ['gates/opencode-bridge/claude-hook-bridge.ts', 'gates/opencode-bridge/install_bridge.py', 'gates/opencode-bridge/test_install_bridge.py', 'q-system/.q-system/capability/expected_tests/gates__opencode-bridge__test_install_bridge.py.json', 'q-system/.q-system/capability/skeleton_only/gates__opencode-bridge__test_install_bridge.py.json']
- required_checks: ['python3 -m pytest -q gates/opencode-bridge/test_install_bridge.py']
- disallowed_files: []

After:
- allowed_files: ['gates/opencode-bridge/claude-hook-bridge.ts', 'gates/opencode-bridge/install_bridge.py', 'gates/opencode-bridge/test_install_bridge.py', 'q-system/.q-system/capability/expected_tests/gates__opencode-bridge__test_install_bridge.py.json', 'q-system/.q-system/capability/skeleton_only/gates__opencode-bridge__test_install_bridge.py.json']
- required_checks: ['python3 -m pytest -q gates/opencode-bridge/test_install_bridge.py']
- disallowed_files: []
