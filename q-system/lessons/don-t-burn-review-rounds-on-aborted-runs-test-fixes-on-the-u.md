---
id: don-t-burn-review-rounds-on-aborted-runs-test-fixes-on-the-u
kind: methodology
title: Don't burn review rounds on aborted runs; test fixes on the unhappy path
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a review process has a fixed cap on rounds, protect each round and make every fix survive its own failure modes.

1. Never wrap a bounded process in a shorter outer timeout. If an automated reviewer or checker has its own documented time limit, an external wrapper with a smaller limit can kill it partway through. The killed run may post nothing yet still count as a round, so you hit the cap early with no feedback to show for it. Either let the tool use its own bound, or make sure an aborted run is not counted as an attempt.

2. Test every fix on the unhappy path before you resubmit. Late-round findings often land in code added during an earlier round, because that code was only checked on the happy path. Before pushing a fix, run the failure and edge branches it touches, not only the case it was written for.

3. Under strict shell modes (for example, treating unset variables as errors), error and diagnostic messages that expand optional variables can crash the script. They also change its exit code, which hides the original error. Use default-value expansion, such as `${VAR:-unset}`, in those messages. Verify by running the script in a stripped environment (for example, `env -i`) with strict mode on.

4. Atomic-write and backup fixes need a placement check. Backup or temp files must not land in a tracked or public location. Put them in a user or state directory, or make sure they are ignored by version control. Resolve the real path (following symlinks) before the atomic rename, so the replace hits the intended target and stays on the same filesystem.

5. Keep behavior consistent across sibling commands. If one command gives users a helpful hint (for example, how to resolve an ambiguous reference), the related commands that hit the same condition should give the same hint.

6. When the cap is reached, write a short root-cause note. Separate the surface symptom from the structural cause, cite the evidence, and list concrete next actions with an owner. Hand the remaining work to a fresh pass rather than patching blindly.
