---
id: identify-processes-by-explicit-markers-and-enumerate-the-cas
kind: methodology
title: Identify processes by explicit markers and enumerate the case matrix up front
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a rule must act on a specific subset of running processes (for example, limiting only the commands a particular tool launched), do not infer membership from incidental attributes such as process name, start time, or process group. Each heuristic works for the cases you happened to inspect and fails for the next one a reviewer tries, which produces repeated rejections that are each patched one case at a time.

How to apply:
1. Establish an explicit contract for identity. Tag the processes you own when you create them, for example with an environment marker, a dedicated process group or session you create yourself, a cgroup or job object, or a recorded list of PIDs. Then select on that tag. If the platform gives no reliable tag, state the limitation openly instead of guessing.
2. Before writing the rule, enumerate the full case matrix as a checklist. Cover every independent dimension: each client or integration that can launch work, single versus compound or pipelined commands, early versus late invocation in the lifecycle, and optional extensions present versus absent. Multiply the dimensions out and test every cell.
3. When a review rejects the change, add the reported case to the matrix and look for the dimension it belongs to. Fix the class of failure, not the single instance, then re-run the whole matrix.
4. Treat a second rejection for a similar reason as a signal that the identification approach is implicit. Stop patching heuristics and introduce an explicit marker.
5. Make the matrix a gate. The change is not ready for review until every cell passes, and the matrix ships with the change so reviewers can check coverage instead of hunting for the missing case.
