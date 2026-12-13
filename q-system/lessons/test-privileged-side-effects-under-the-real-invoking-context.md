---
id: test-privileged-side-effects-under-the-real-invoking-context
kind: methodology
title: Test Privileged Side Effects Under the Real Invoking Context
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Permissions often belong to the caller, not to the resource. Whether a process can write to a location, reach a device, or read a secret can depend on who launched it: an interactive shell, a scheduler, a service manager, a CI runner, or a container. A test suite run from a developer shell inherits that shell's permissions. It can pass every case and still prove nothing about the scheduled or daemonized run that matters in production.

How the gap forms:
1. Fixtures model the property you thought about (for example, "this path is on a different volume") and silently assume the property you didn't ("this process may write there").
2. Dry runs and read-only previews execute from the same interactive context and skip the write path, so they cannot reveal a write-permission failure.
3. Earlier successful runs were done by hand. "Target X is writable" gets recorded as a fact when it was only true for that caller. Nobody notices that no automated job has ever performed that side effect in that context.

Practices:
- Before shipping anything that runs unattended, list every privileged side effect it performs: writes, deletes, network calls, device access, keychain or secret reads. For each one, name the exact execution context it will run in.
- For each side effect, ask: "Has anything ever done this, from this context, before?" Search existing scheduled jobs and service definitions for the target. If the answer is no, treat it as an unverified implicit contract, not an inherited fact.
- Add at least one smoke check that performs a real, minimal, reversible side effect (write a canary file, then remove it) through the real launcher. Do not substitute a shell invocation that imitates it.
- Run this check before trusting the full job, and run it again after OS, policy, or permission changes.
- Make the job fail fast with a clear error when the context lacks a permission. Probe access at startup instead of failing midway through the work.
- In reviews and test plans, record the execution context as an explicit dimension alongside inputs and environment. Passing tests, mutation runs, and review rounds all count as evidence only for the contexts they actually ran in.
- When documenting that a resource is "accessible", always qualify it with who accessed it and how.
