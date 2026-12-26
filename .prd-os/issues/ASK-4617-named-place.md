---
id: ASK-4617-named-place
title: The author's list names the reviewed place and never calls it gone
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/author-places.py
  - q-system/.q-system/scripts/test_author_places.py
  - q-system/.q-system/scripts/test/test-review-delta-round.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_author_places.py
  - bash q-system/.q-system/scripts/test/test-review-delta-round.sh
required_reviews: []
work_order: stated
run_step: "python3 -m pytest -q q-system/.q-system/scripts/test_author_places.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T10:41:52Z -->

# The author's list names the reviewed place and never calls it gone

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

The author's list for the reviewer never says that a place is gone while it is still there.
1. The place the review named, which same_fault.py stores with an empty text and an empty sha, reads "the named place".
2. A blank line that the search found, stored with an empty text and its sha, reads "a blank line".
3. A test runs the real writer and then the list, so a change in what the writer stores goes red here.

## Work order

Outcome: The author's list for the reviewer never says that a place is gone while it is still there. 1. The place the review named, which same_fault.py stores with an empty text and an empty sha, reads "the named place". 2. A blank line that the search found, stored with an empty text and its sha, reads "a blank line". 3. A test runs the real writer and then the list, so a change in what the writer stores goes red here.
Readers: the review model reads the list in comments.txt from round 2, through pr-review-agent.sh
Writers: same_fault.py answer_places, called by issue_findings.py set-disposition --search, is the one writer of places; it stays as it is
Callers: pr-review-agent.sh is the one caller of author-places.py
Copies: none found
Deliberate break: In author-places.py the text "the named place" becomes "no longer found" again; test_author_places.py has to go red.
Live check: python3 -m pytest -q q-system/.q-system/scripts/test_author_places.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The author's list names the reviewed place and never calls it gone
