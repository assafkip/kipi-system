---
id: verify-tool-claims-in-source-code-not-documentation
kind: methodology
title: Verify tool claims in source code, not documentation
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When evaluating a third-party tool for properties that matter to risk decisions — such as what data it collects or transmits, where it sends network traffic, whether it stores credentials, or what licence actually governs its use — base the verdict on the code itself rather than on its documentation, marketing copy, or repository structure.

Why: documentation describes intent and is often stale, incomplete, or optimistic. Directory layout and file names suggest behaviour but do not prove it. Surface-level review routinely misses things like default-on telemetry, outbound calls buried in helper modules, optional dependencies with different licences, vendored code under separate terms, or licence headers in files that contradict the top-level licence file.

How:
1. Treat documentation as a list of hypotheses to check, not as evidence.
2. For privacy claims, search the code for network calls, analytics or telemetry libraries, hard-coded endpoints, environment variables that toggle reporting, and any reads of credentials, tokens, or user files. Confirm what is enabled by default.
3. For licence claims, check the top-level licence file, per-file headers, vendored or bundled third-party code, and the licences of declared dependencies, especially ones pulled in by default.
4. Record each verdict with the specific code evidence that supports it, and note where the code contradicted the documentation.
5. Re-check when the tool version changes; verdicts are tied to the code you actually read.

Scope: this applies when source is available. For closed-source or hosted-only tools, you can only judge from their public statements and observable behaviour; label such verdicts as lower-confidence and based on vendor claims rather than verified code.
