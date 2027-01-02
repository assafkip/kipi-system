---
id: road-38-only-what-he-can-do
title: Only what he alone can do reaches him, as one mail when it is ready
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/test/test_cap_ladder.py
  - plugins/kipi-core/hooks/search-route-next.py
  - plugins/kipi-core/hooks/search-routes.json
  - plugins/kipi-core/hooks/test_search_route_next.py
  - plugins/kipi-core/hooks/hooks.json
  - plugins/kipi-core/.claude-plugin/plugin.json
  - q-system/.q-system/capability/expected_tests/plugins__kipi-core__hooks__test_search_route_next.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-core/hooks/test_search_route_next.py
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_cap_ladder.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-38-only-what-he-can-do.md
required_reviews: []
bypass_check: "python3 -m pytest -q plugins/kipi-core/hooks/test_search_route_next.py"
gate_lifecycle: regression
depends_on: [road-04-built-search, road-11-work-order]
new_files:
  - plugins/kipi-core/hooks/search-route-next.py
  - plugins/kipi-core/hooks/search-routes.json
  - plugins/kipi-core/hooks/test_search_route_next.py
  - q-system/.q-system/capability/expected_tests/plugins__kipi-core__hooks__test_search_route_next.py.json
deliverables_count: 4
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-46 at=2026-12-23T11:58:48Z -->

# Only what he alone can do reaches him, as one mail when it is ready

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: a replay of 2026-12-22 gives one mail at the minute the command was ready, and 0 messages about search credit.

Founder, 2026-12-22 4:11 PM Pacific, asked three times, verbatim: "I'm not going to be in front of the computer all the time. So you'll have to find a way to let me know to come and do it." And then: "Email is enough". At 3:39 PM: "we have other web search tools like Apify. Don't come to me with search credit problems if you can find a different avenue."

### What happened

- One command needed his hand. One watcher in one session was going to tell him, and a watcher ends with its session.
- A recorder and a sender for such asks exist: `cap-ladder.py --founder-ask` and `notify_new_asks`. They send through Chief's phone gate, say how many asks there are, and know nothing about when one is ready.
- A research run stopped with nine open questions when one search tool had no credit left. The others were not tried.

### What changes

- `--founder-ask` gets three fields: the one command he runs, a check that says the command is ready, and a check that says it is done. The sender waits for the first and sends once. The second check ends the ask by itself. An ask with a command and no done check is refused.
- An ask with a command goes as one mail from his own account to himself. It has what, why, the command and how long it takes. The other asks go through Chief as today. There is one sender, `notify_new_asks`, and no second one.
- Before the code: find what can send that mail from a job. A session has a mail tool, and a job may not. Mail to himself passes the gate already, and `road-32-mail-gate-rest` has what is left of that work. If a job has no sender, the ask goes through Chief, and the spec says so. No new login is added for it.
- `search-route-next.py` runs after a search or fetch tool. When the answer says the credit, the quota or the plan limit is used up, it prints the next tool in `search-routes.json` for that kind of question. Reddit keeps its one road and is never in the list.
- An ask about search credit is refused by the recorder while a tool in that list has not been tried in this session. The refusal names it.

One mutant for each decision point, and each must turn a named test red: (1) the mail goes before the command is ready; (2) the same ask is sent twice; (3) an ask stays open after its done check passes; (4) an ask with no done check is taken; (5) a credit error prints no next tool; (6) an ordinary error counts as a credit error; (7) a credit ask passes with a tool untried.

The first required check is a new test file. Commit it red before the code. No test sends a mail or reads a real mailbox.

RUN step (the deployed path, output kept): record one ask with a harmless command, a ready check that is true and a done check that is false. One mail arrives. Make the done check true and run the sweep: the ask is closed, and no second mail comes. Dry run: the sender's dry mode, which prints what it would send.

Linear ticket: ASK-3829. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] An ask that needs his hand is sent once, when its command is ready, and ends by itself when its check passes
- [ ] It is one mail from him to himself, or Chief when a job has no sender
- [ ] A search tool with no credit left gets the next tool printed, in the same turn
- [ ] An ask about search credit is refused while another tool was not tried
