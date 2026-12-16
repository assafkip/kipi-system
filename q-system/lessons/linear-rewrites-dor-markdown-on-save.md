---
id: linear-rewrites-dor-markdown-on-save
kind: pattern
title: Linear rewrites Definition of Ready markdown on save
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

Linear normalises an issue description on save: a bare `name.py` becomes an autolink (.py reads as a domain), a bare `~/` path gets a backslash, `-` bullets become `*`, an issue id becomes a full link, and a blank line is inserted after a `**Files:**` or `**Check:**` label followed by bullets. A field parser that stops at a blank line then reads Files as empty, and a splitter that copies Outcome verbatim hands the mangled text to the builder.

How to apply:
- In Outcome, backtick every file name and every ~ path, and write it as one paragraph.
- Put paths and checks inline on the label line.
- In Check, each backticked span becomes a required check, so never backtick a script name there; write it as prose.
- Fetch the stored payload by code, never by hand, and dry-parse the entry before and after the save.
