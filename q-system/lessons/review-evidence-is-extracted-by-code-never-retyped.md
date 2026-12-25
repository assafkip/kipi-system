---
id: review-evidence-is-extracted-by-code-never-retyped
kind: pattern
title: Review evidence is extracted by code, never retyped
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

When a subagent reviewer's output becomes evidence (a file that is hashed as proof the reviewer ran), write the file with code: parse the agent's transcript JSONL, take the last assistant message's text blocks, and write that. Print only its length and first line. Never retype it from a completion notice: a retyped copy is a paraphrase under the reviewer's seal.

How to apply: find the reviewer's transcript output, iterate its JSON lines, keep the last assistant text, assert it carries the reviewer's sign-off line, then write a header plus that text. Do not read the transcript into context; it can be huge.
