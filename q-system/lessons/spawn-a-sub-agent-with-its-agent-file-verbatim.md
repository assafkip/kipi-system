---
id: spawn-a-sub-agent-with-its-agent-file-verbatim
kind: pattern
title: Spawn a sub-agent with its agent file verbatim, never a paraphrase
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_g.py
---

The spawn prompt is the only channel a sub-agent has. It inherits nothing from the orchestrator's context, so whatever the orchestrator writes is its whole world. An orchestrator that writes the prompt from its own understanding of the agent file drops details silently: a lead-sourcing agent told to search three platforms searched one, because the paraphrase lost the list. Simple agents hide the defect; agents with specific instructions break.

How to apply:
1. Read the agent's file when you are about to spawn it, not upfront.
2. Take the body after the frontmatter, substitute its variables, and pass the agent file body verbatim as the prompt.
3. Never skip the read to save tokens. The read is cheap; the paraphrase fails silently.
