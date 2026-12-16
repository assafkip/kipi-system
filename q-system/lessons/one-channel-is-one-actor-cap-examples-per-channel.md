---
id: one-channel-is-one-actor-cap-examples-per-channel
kind: methodology
title: In example collection one channel is one actor, so cap examples per channel
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

When collecting examples of abuse for a client sheet, a channel (an account, a seller, a page) is the threat actor. Once a channel is confirmed, more items from it add nothing to the client's real question, which is how wide the problem is. A capped run that walked channel by channel filled 48 of 50 target hits from a single channel: the count looked done and said nothing about breadth.

Rule: Count toward any target with a per-channel cap (default 3). Order candidate lists one per channel per pass (round robin), never channel by channel.

How to apply: if the capped count lands under the target, report the real number. Never lift the cap to reach the target; breadth over depth is the point of the cap.
