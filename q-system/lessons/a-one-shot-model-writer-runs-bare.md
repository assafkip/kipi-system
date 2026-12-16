---
id: a-one-shot-model-writer-runs-bare
kind: pattern
title: A one-shot model writer runs bare
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

A one-shot `claude -p` call that writes text (a document, a reply) must run bare (no setting sources, no tools, empty working directory) when its prompt carries everything it needs. A non-bare call loads the user's Stop hooks, and a Stop hook that refuses a word in the answer makes the model answer the refusal with a note, so the note ships as line 1 of the document. A live probe returned the prompt verbatim when bare and the hook's rewrite when not.

How to apply: when model output carries chatter, find the writer session's transcript and grep it for a hook blocking error before changing the prompt: the Stop hook runs after any wording you add. Check every new model-call site for its bare setting; an agent-mode caller cannot be bare.
