---
id: prove-a-chat-bot-change-where-the-founder-reads-it
kind: pattern
title: Prove a chat bot change where the founder reads it, in the real chat client
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

When a bot change has to be proven where the founder sees it (a reply, a brief, a ping in Telegram), open the chat in the real client through the browser extension and read the message. Logs, receipts and send results are not that proof: they say the send ran, not what arrived.

How to apply: after a deploy that changes what a bot sends, open Telegram Web in a new tab, find the bot's chat, read the delivered message. Reading is fine; sending anything from the founder's account needs his yes.
