---
id: ASK-4617-close-receipt
title: Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/order-close-delta.py
  - q-system/.q-system/tests/test_order_close_delta.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_order_close_delta.py
required_reviews: []
work_order: stated
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_order_close_delta.py -k receipt"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T23:34:51Z -->

# Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

An approval survives the close of an order that needs a runtime receipt, so such a close pays no second read (1775 and 1780 each paid one). 1. order-close-delta.py takes .prd-os/reviews/<order>-runtime-receipt.json as part of the close when the one close row of the same push names that path and the sha256 of its bytes. 2. A file changed after the seal, the receipt of another order, a row that names another path and a row without a receipt stay a no, each with its reason. 3. Everything else beside the close stays a no: a code line next to a good receipt is read again.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: An approval survives the close of an order that needs a runtime receipt, so such a close pays no second read (1775 and 1780 each paid one). 1. order-close-delta.py takes .prd-os/reviews/<order>-runtime-receipt.json as part of the close when the one close row of the same push names that path and the sha256 of its bytes. 2. A file changed after the seal, the receipt of another order, a row that names another path and a row without a receipt stay a no, each with its reason. 3. Everything else beside the close stays a no: a code line next to a good receipt is read again.
Readers: approval_carry_paths in pr-verdict-lib.sh reads the one line this script prints
Writers: issue_runner.py close writes the runtime_receipt seal into the close row
Callers: pr-verdict-lib.sh is the one caller
Copies: none found: receipt-carry-approval.sh and receipts-ledger-check.py read receipt fragments, not this file
Deliberate break: The comparison of the file's hash with the seal is taken out; the case with one changed byte has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_order_close_delta.py -k receipt

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts
