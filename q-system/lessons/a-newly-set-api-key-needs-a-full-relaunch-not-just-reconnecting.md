---
id: a-newly-set-api-key-needs-a-full-relaunch-not-just-reconnecting
kind: pattern
title: A newly set API key needs a full relaunch, not just reconnecting an MCP
date: 2026-11-02
held_by: q-system/.q-system/tests/test_mcp_env_relaunch.py
---

A shell profile is read by new shells, not by processes that are already running. An API key added there stays invisible to the current tool session, so reconnecting an MCP server repeats the same missing-key failure: the server inherits the session's stale environment.

How to apply:

1. Quit the tool completely after adding or changing the key.
2. Open a fresh terminal, confirm the variable is set without printing its value, and relaunch from that terminal.
3. Do not treat an MCP reconnect as a fix for an environment-variable change.
4. Limit: this applies to values read at process start. A setting changed inside the running session does not need this.
