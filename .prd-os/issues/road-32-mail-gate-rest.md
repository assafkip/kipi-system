---
id: road-32-mail-gate-rest
title: What is left of the mail gate: every mailbox is audited, and every sending tool meets the gate
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - automation/sent_mail_audit.py
  - automation/test_sent_mail_audit.py
  - automation/com.kipi.sent-mail-audit.plist
  - automation/outbound-gate-widen-settings-proposal.json
  - automation/mcp_exit_gate.py
  - q-consult/config/sent-audit.json
  - q-consult/pipeline/tests/test_exit_matcher_widened.py
  - q-consult/pipeline/tests/test_mail_to_self_no_receipt_ask_6991.py
  - q-consult/pipeline/tests/test_gmail_accounts_gated_ask_6991.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q automation/test_sent_mail_audit.py
  - python3 -m pytest -q q-consult/pipeline/tests/test_exit_matcher_widened.py
  - python3 -m pytest -q q-consult/pipeline/tests/test_mail_to_self_no_receipt_ask_6991.py
  - python3 -m pytest -q q-consult/pipeline/tests/test_gmail_accounts_gated_ask_6991.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-32-mail-gate-rest.md
required_reviews: []
bypass_check: "python3 -m pytest -q automation/test_sent_mail_audit.py"
gate_lifecycle: regression
deliverables_count: 4
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-32 at=2026-12-23T11:58:48Z -->

# What is left of the mail gate: every mailbox is audited, and every sending tool meets the gate

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: the daily audit names every connected mailbox as read or COULD NOT READ (1 is read today), 0 sending tools of a connected account are outside the gate in all Claude logins, and mail that goes only to the founder's own addresses is let through in 5 of 5 replays.

Founder, voice, 2026-12-22 6:35 PM Pacific, verbatim: "ensure in code that emails that you send to me don't go through the gate."

### What is built already

- Mail only to his own addresses passes with no receipt. Merged in the consulting repository as 1103 on 2026-12-22 at 7:44 PM and run at 7:46 PM with one real mail. One stranger in cc is still refused.
- The gate's code covers every connected Gmail account by the shape of the tool name. Merged there as 1104 at 8:25 PM. It is not live: one settings entry is missing.

### What is left

- The audit of sent mail reads one mailbox. It must take the list of connected accounts, read each Sent folder, and print one line for each. A mailbox it cannot read is COULD NOT READ and fails the run. It is never "nothing".
- The older settings proposal (from ASK-5359: Slack canvas, Slides, Sheets share, Calendar invites) was never applied. Read it again against the connectors of today, drop what the newer entry covers, and leave one proposal file for all of it. A test compares its matcher with the tool names the connectors offer and fails on a sending tool that is not matched.
- The backup Claude logins get the entry only when `apply-claude-changes.sh --mirror-logins` is run. The audit compares the hook entries of each login with the main one and prints a difference.
- `reply` to a thread that only he is in, and an edit of a draft, still need a receipt. That stays. A reply has no recipient in the call, and a free draft could be sent on to a stranger.

### Who applies the settings

The entry changes his security settings, so an agent does not apply it. The proposal and one command are ready for him. The audit prints "settings entry missing" each day until it is there, so it cannot be forgotten. The spec closes at BUILT, and the ticket closes after the entry is live.

This one is built in the consulting repository. Its paths are that repository's paths. The runner is told that repository when it is opened. No client name and none of his addresses go in this spec.

One mutant for each decision point, and each must turn a named test red: (1) a second mailbox is skipped in silence; (2) an unreadable mailbox reads as empty; (3) one stranger in cc passes as mail to self; (4) a sending tool with a new prefix is not matched; (5) a login without the entry is not reported.

RUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.sent-mail-audit`, then read its output: one line for each mailbox and one for each login. Then send one mail to himself from each connected account.

Linear ticket: ASK-6991. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The audit reads the Sent folder of every connected account and names each one it could not read
- [ ] One settings proposal covers every sending tool of the connected accounts, checked against the tool names
- [ ] The audit reports a Claude login that lacks the gate's entry
- [ ] Mail that goes only to his own addresses passes, and one stranger in to, cc or bcc is refused
