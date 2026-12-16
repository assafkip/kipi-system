---
id: a-repo-the-founder-calls-dead-is-never-synced
kind: pattern
title: A repo the founder calls dead is never synced or asked about again
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

When the founder says a repo is dead ("forget the X repo, it's dead"), never ask for its sync token again and never sync it; retiring its registry row is the systems engineer's call, not his.

Also from that sync: an updater that stops on a repo's uncommitted registry file is reading the primary checkout, not main; never stash another session's files to get past it; and silence from a fleet-wide apply step is not permission.
