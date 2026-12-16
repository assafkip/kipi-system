---
id: the-reverse-tool-pins-its-mcp-and-vendored-skill-together
kind: pattern
title: The reverse-engineering tool pins its MCP and its vendored skill together
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

The personal reverse-engineering tool wraps an external RE agent. Its MCP server is local scope (that project folder only), pinned to one version, and the vendored skill copy moves in lockstep with that pin: bump one, bump both. It compares each feature of a product to what the fleet already has and writes how to build the gap.
