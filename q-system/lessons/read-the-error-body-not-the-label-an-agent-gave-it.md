---
id: read-the-error-body-not-the-label-an-agent-gave-it
kind: pattern
title: Read the error body, not the label an agent gave it
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_g.py
---

A sub-agent that reports a specific error ("503 infra error") is stating a hypothesis. Agents have repeatedly mislabeled a 404 "object not shared with the integration" as a 503 outage. The label matched a self-healing rule (service hard-down means stop), so for three days nothing investigated the real 404, which had a different class and a different fix.

How to apply:
- Treat a reported status code as unconfirmed until you run the failing call yourself and read the raw response body.
- Classify by the body (status, error code, message), never by the agent's summary of it.
- In any retry or self-healing step: Log the actual HTTP status, error code, message and request_id verbatim. Do not paraphrase or classify in the log.
