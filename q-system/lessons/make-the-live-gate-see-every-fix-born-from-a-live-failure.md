---
id: make-the-live-gate-see-every-fix-born-from-a-live-failure
kind: methodology
title: Make the live gate see every fix born from a live failure
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: the same production failures keep coming back after their fixes merge. Each round costs more because new fixes stack on diagnoses that were never confirmed.

Usual structural cause: "done" is defined as "merged", not "verified live". Any live end-to-end gate that does exist only covers a curated list of work items. Fixes that come out of incidents never get added to that list, so they skip the one check meant to catch them.

How to detect it:
1. Take the work items for recent live failures and ask the live gate for each one's result. If the gate errors, has no entry, or skips the item, the item is outside the gate's population.
2. Count how many incident-driven items appear in the gate's registry. A count of zero for recent ones confirms the gap.
3. Dry-run the gate and compare the items it covers with the items actually under live investigation.
4. Audit review gates that count a resolved thread as closed. A blocking finding answered with "accepted by design, filed separately" and then resolved will pass the gate. The follow-up often merges minutes later without fixing the real failure path.
5. Check what the fix's tests run against. If they use fixtures whose shape the incident never had, the test proves nothing about the incident.

How to fix it:
- Define done as "observed working on the real path that failed", not as "merged".
- Enroll every item created from a live failure in the live gate automatically. The default should be opt-out, never opt-in.
- Require the diagnosis to be checked against primary evidence (logs, transcripts, traces) before a fix is written.
- Build regression tests from the captured shape of the real incident, not from existing fixtures.
- Do not let "resolved" stand in for "fixed" on blocking review findings. A deferred blocker should keep the original item open, linked to its follow-up.
- Before closing an incident, list every known failure path and confirm each one is either fixed and verified live, or explicitly tracked. Partial fixes often leave the primary path broken.
