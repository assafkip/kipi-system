---
id: re-approve-modified-integrity-checked-hooks-by-updating-the-
kind: methodology
title: Re-approve modified integrity-checked hooks by updating the trusted hash record
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Some setups protect hook or automation scripts with an integrity guard: a trusted record (typically owned by a privileged account so ordinary processes cannot tamper with it) lists each protected script together with the expected hash of its content. When a protected script is edited, the guard detects that the hash no longer matches and keeps warning until the trusted record is updated.

How to clear the warning correctly:
1. Recognize that the guard compares stored hashes with what is on disk. It does not read conversational acknowledgements, so replying to the warning, confirming intent in chat, or rerunning the session will not stop it.
2. Review the modified script and confirm the change is intended and safe before re-approving it. Re-approval is a trust decision, not a formality.
3. Compute the new hash of the script using the same algorithm the guard uses.
4. Write that hash into the trusted record with a deliberate privileged command, replacing the old entry for that script. Keep the record's ownership and permissions unchanged so it stays tamper-resistant.
5. Trigger the guard again and confirm that the warning is gone. If it continues, check for a path mismatch, a hash algorithm mismatch, line-ending or whitespace differences, or a cached copy of the record.

Scope and limits:
- This procedure only applies to scripts that already have an entry in the trusted record. A new script has to be registered in the record first, which is its own explicit approval step, before any hash update can take effect.
- Do not weaken the guard to avoid the step, for example by loosening permissions on the record or disabling the check. Doing so removes the protection the guard is there to provide.
- Treat repeated warnings after edits as a sign that the approval step was skipped. They do not mean the guard is broken.
