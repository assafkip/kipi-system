---
id: a-blocked-branch-delete-is-an-approval-request
kind: pattern
title: A Blocked Branch Delete Is An Approval Request
date: 2026-10-29
held_by: q-system/.q-system/tests/test_guard_argv_spellings.py
---

## Problem

A safety-hook denial on a branch delete reads like a dead end. The tempting exits are a different spelling, a session-wide bypass, or abandoning the cleanup. Each one either defeats the control or leaves the branch behind.

## Pattern

The denial is the approval step, not a failure. It names a one-shot code bound to the exact command and working directory. Supply that code out-of-band, then run the identical command once. A changed command needs a new grant; the grant is not a session permission.

## How to apply

- Read the reason and the approval code from the denial. Do not retry the same command unchanged.
- Get the code from the person who owns the destructive operation, then run the same command in the same directory once.
- Use the merged-only delete form first when it can prove the branch is merged; that needs no approval. Escalate to the forced form only for work that would actually be discarded.
- With no approver available, stop and name the blocked command.
