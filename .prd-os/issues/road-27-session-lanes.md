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
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-27-session-lanes.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/scripts/test_agent_brief_one_job_guard.py"
gate_lifecycle: regression
deliverables_count: 7
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-21 at=2026-12-23T11:58:48Z -->

# A session starts a lane only with room on the machine and no study owed for its class

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: the starts of 2026-12-22 replay with at most 3 session lanes let through (7 were started), the third lane of the split-at-cap class is refused until its study exists, 4 of 4 briefs with an invented disk stop are refused (6, 7, 8 and 10 GB), 0 of 20 ordinary recorded briefs are refused, and the two build briefs on Sonnet of 2026-12-23 are both refused.

### What happened

- At 5:02 PM Pacific on 2026-12-22 the lead had seven session lanes running beside the fleet worker. The 1-minute load went to 90 and swap to 10.6 of 11.3 GB. Four build lanes had to be stopped. The fleet worker has a load and memory gate. Session lanes have none.
- The same afternoon three finished changes were split or about to be split for one cause. The lead named a fix and started no study. Founder, voice, 5:35 PM, verbatim: "you were just saying that a thing happened 3 times in an afternoon. Isn't that a trigger for a full RCA of why it happened and then a full fix?" His earlier ruling, 2:25 PM: "because we don't do patches, we fix things at the core." The class stop is asked at the worker's pick (`road-10`) and at the commit. Nobody asks it when a session starts a lane.

### What changes

- `session_lane_gate.py` is new. `agent-brief-one-job-guard.py` calls it. That hook is already wired for the Agent tool in both settings files and runs from the pinned checkout.
- A lane is a brief that asks for a build or a PR. A read-only brief is not a lane and always passes.
- Load: a lane is refused when the 1-minute load is 15 or more, or when three session lanes are live. A live lane is a lane mark whose session still shows signs of life. The refusal prints the numbers and the wait command to run. An unreadable mark counts as live. An unreadable load passes and says so.
- Class: the brief's tickets and title go to `stop_answer` in `problem_classes.py`, the same answer the worker uses. A stopped class lets only its study through.
- Three cases of one ladder outcome in 24 hours stop that outcome's class at the third. `problem-classes.json` gets the split-at-cap class with its three cases: ASK-7814, ASK-7444 and ASK-7789.
- Limits: a brief may not carry a resource limit that no file holds. On 2026-12-22 the lead's briefs said 6, 7 and 10 GB, and the re-review said 8. A lane and the batch stopped with more than 5 GB free. Founder, voice, about 7:30 PM, verbatim: "Where are these limits coming from? We never had a 7 gigabyte limit". The guard finds a number with a unit of disk (GB, GiB, MB, gigabytes) in a sentence that also has free, disk, stop, pause, wait, floor or below. It compares it with `FLOOR_GB`, imported from `disk_janitor.py` (5.0 today). Another number is refused, and the refusal prints the constant, its file and the sentence. A sentence that reports a measurement passes when it has no stop word (stop, pause, wait, do not start, at least). Memory sizes and file sizes are not limits and pass. For load and for the count of lanes the one source is this gate's own constants, and a brief that names another number for those is refused the same way. If the constant cannot be read, the brief passes and one line says NOT CHECKED.
- Measure first: the four build lanes were started by the Workflow tool, not by a direct Agent call. Log which hook event fires for a lane started that way. If the Agent hook does not see it, add the matcher to both settings files.
- The third fault of that day, a brief that sent a lane to `cap-ladder.py --apply` without reading the next rung, is not fixed here. The tool refuses it in `road-08b-cap-keeps-the-work`.

One mutant for each decision point, and each must turn a named test red: (1) the load limit is ignored; (2) a fourth lane passes; (3) a read-only brief is refused; (4) a stopped class lets a patch through; (5) the study itself is refused; (6) an unreadable mark counts as no lane; (7) a brief with a 7 GB stop passes; (8) a brief with the real 5 GB stop is refused; (9) a brief that only reports "6.9 GB free" is refused.

RUN step (the deployed path, output kept): with a folder of three live marks, `KIPI_LANES_DIR=/tmp/road27-lanes python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/agent-brief-one-job-guard.py < /tmp/road27-brief.json; echo $?`. It prints the refusal with the lane count and exits 2. The same brief with an empty folder and a load under 15 exits 0.

### The model of a build agent

RULE-2026-11-13-B says a build never runs on Sonnet or Haiku unless a quality receipt says it is as good, and that "Interactive build agents fall under the same rule". RULE-2026-12-19-ROUTE says who builds ticket work. Founder, 2026-11-13, verbatim: "its critical that we dont use sonnet if the quality of the work is not as good." The worker and the reviewer are held by `model-routing.json` and its test. A session is not. On 2026-12-23 the lead started two build agents on Sonnet and nothing refused it. The ticket for this check, ASK-4765, was canceled in a cut of old tickets.

Checked first: nothing close to it exists. The hooks on an Agent call do not read the model. The brief hook reads only the title and the text. It is the right place, because it is wired already, and this gate is called from it. `road-34-sessions-join` was the other choice. Its hook looks at `gh pr create`, which is after the build, and it lands late.

- The model of a lane is the `model` in the call. With none, it is the one in the agent's own definition. With neither, it is the parent's.
- A lane on a Sonnet or Haiku model is refused, exit 2, unless a receipt for its class is at `quality_receipts.path` in `model-routing.json`. The same rule that `test_model_routing.py` applies decides whether a receipt is valid. The refusal prints his sentence, the class and the path.
- A brief that only reads or searches is not a lane and passes on any model. The skip marker of the brief hook does not turn this off.
- First prove, with a recorded call (`probe_hook_envelope.py`), that the hook gets the `model` field, also for a lane started by the Workflow tool. If it does not, this part stays PLANNED and the spec says so.

Cases: a build on Sonnet, on Haiku, on Opus, with no model, with an agent definition that names Sonnet, with a valid receipt, with a receipt for another class, a read-only brief on Haiku, and a build on Sonnet with the skip marker. Mutants: (10) the model is not read; (11) the definition's model is ignored; (12) any receipt opens every class; (13) the skip marker lets it through.

Linear ticket: ASK-7785. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A build lane is refused at a 1-minute load of 15 or more, or with three session lanes live, and the refusal prints the numbers
- [ ] A build lane for a stopped class is refused until its study exists. The study itself passes
- [ ] The same ladder outcome three times in 24 hours stops its class at the third
- [ ] The split-at-cap class is in the class ledger with its three cases
- [ ] A lane started by the Workflow tool passes through the same gate, shown from a logged event
- [ ] A brief with a disk, load or lane limit that differs from the constant in code is refused, and the refusal names the constant and its file
- [ ] A build brief on Sonnet or Haiku with no quality receipt is refused, whether the model is in the call or in the agent definition
