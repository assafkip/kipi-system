---
id: road-27-session-lanes
title: A session starts a lane only with room on the machine and no study owed for its class
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/session_lane_gate.py
  - q-system/.q-system/scripts/agent-brief-one-job-guard.py
  - q-system/.q-system/scripts/problem_classes.py
  - q-system/.q-system/problem-classes.json
  - q-system/.q-system/scripts/test_agent_brief_one_job_guard.py
  - q-system/.q-system/tests/test_problem_classes.py
  - .claude/settings.json
  - settings-template.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_agent_brief_one_job_guard.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_agent_brief_one_job_guard.py
  - python3 -m pytest -q q-system/.q-system/tests/test_problem_classes.py
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/scripts/test_agent_brief_one_job_guard.py"
gate_lifecycle: regression
deliverables_count: 5
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-21 at=2026-12-23T02:04:20Z -->

# A session starts a lane only with room on the machine and no study owed for its class

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: the starts of 2026-12-22 replay with at most 3 session lanes let through (7 were started), the third lane of the split-at-cap class is refused until its study exists, and 0 of 20 ordinary recorded briefs are refused.

### What happened

- At 5:02 PM Pacific on 2026-12-22 the lead had seven session lanes running beside the fleet worker. The 1-minute load went to 90 and swap to 10.6 of 11.3 GB. Four build lanes had to be stopped. The fleet worker has a load and memory gate. Session lanes have none.
- The same afternoon three finished changes were split or about to be split for one cause. The lead named a fix and started no study. Founder, voice, 5:35 PM, verbatim: "you were just saying that a thing happened 3 times in an afternoon. Isn't that a trigger for a full RCA of why it happened and then a full fix?" His earlier ruling, 2:25 PM: "because we don't do patches, we fix things at the core." The class stop is asked at the worker's pick (`road-10`) and at the commit. Nobody asks it when a session starts a lane.

### What changes

- `session_lane_gate.py` is new. `agent-brief-one-job-guard.py` calls it. That hook is already wired for the Agent tool in both settings files and runs from the pinned checkout.
- A lane is a brief that asks for a build or a PR. A read-only brief is not a lane and always passes.
- Load: a lane is refused when the 1-minute load is 15 or more, or when three session lanes are live. A live lane is a lane mark whose session still shows signs of life. The refusal prints the numbers and the wait command to run. An unreadable mark counts as live. An unreadable load passes and says so.
- Class: the brief's tickets and title go to `stop_answer` in `problem_classes.py`, the same answer the worker uses. A stopped class lets only its study through.
- Three cases of one ladder outcome in 24 hours stop that outcome's class at the third. `problem-classes.json` gets the split-at-cap class with its three cases: ASK-7814, ASK-7444 and ASK-7789.
- Measure first: the four build lanes were started by the Workflow tool, not by a direct Agent call. Log which hook event fires for a lane started that way. If the Agent hook does not see it, add the matcher to both settings files.
- The third fault of that day, a brief that sent a lane to `cap-ladder.py --apply` without reading the next rung, is not fixed here. The tool refuses it in `road-08b-cap-keeps-the-work`.

One mutant for each decision point, and each must turn a named test red: (1) the load limit is ignored; (2) a fourth lane passes; (3) a read-only brief is refused; (4) a stopped class lets a patch through; (5) the study itself is refused; (6) an unreadable mark counts as no lane.

RUN step (the deployed path, output kept): with a folder of three live marks, `KIPI_LANES_DIR=/tmp/road27-lanes python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/agent-brief-one-job-guard.py < /tmp/road27-brief.json; echo $?`. It prints the refusal with the lane count and exits 2. The same brief with an empty folder and a load under 15 exits 0.

Linear ticket: ASK-7785. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A build lane is refused at a 1-minute load of 15 or more, or with three session lanes live, and the refusal prints the numbers
- [ ] A build lane for a stopped class is refused until its study exists. The study itself passes
- [ ] The same ladder outcome three times in 24 hours stops its class at the third
- [ ] The split-at-cap class is in the class ledger with its three cases
- [ ] A lane started by the Workflow tool passes through the same gate, shown from a logged event
