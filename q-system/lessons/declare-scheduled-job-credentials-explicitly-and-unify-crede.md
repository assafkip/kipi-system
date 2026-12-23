---
id: declare-scheduled-job-credentials-explicitly-and-unify-crede
kind: pattern
title: Declare scheduled-job credentials explicitly and unify credential resolvers
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem pattern: Background jobs started by a service manager (launchd, systemd, cron, CI runners) do not inherit the interactive shell's environment. Credentials that developers load through shell startup files are missing when the same scripts run unattended. If nothing declares which secrets each job needs, the gap gets patched one entrypoint at a time while every other job stays broken. A second failure often compounds the first. Several code paths resolve the same credential differently. When the expected value is absent, one may silently fall back to a privileged personal credential, so actions get attributed to the wrong identity with no error.

How to prevent it:
1. Treat a job's environment as an explicit contract. For each scheduled job, list the credentials it requires. Load them through one shared, sourced env-loader that every unattended entrypoint calls. Do not add per-script patches.
2. Audit the job definitions themselves. Dump every service or job definition and check which credential variables it actually carries. Flags and paths alone are not evidence that the job has credentials.
3. Write one canonical credential resolver per external service and import it everywhere. Inventory every function that reads the credential, compare their lookup orders, and remove the divergent copies.
4. Never let a resolver fall back silently to a personal or administrator credential in unattended contexts. Fail loudly, or require an explicit service identity.
5. Point guards at what the system actually does, not at a proxy. An attribution check should call the same resolver the code uses and verify the identity it returns. Checking only that an env var is set can block legitimate work while missing the real leak.
6. Verify from the outside. Query the external system for recent records created by unattended jobs and check the recorded author or identity. This catches misattribution that local checks miss.
7. When the same gap gets fixed a second time in a different place, stop and fix the shared contract. Recurring point fixes are a signal of a latent, system-wide defect.
