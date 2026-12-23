Delta review of ASK-7790 part two, 9b4dd2cda..126c878a5 (what changed after the full review in ASK-7790-part2-r4.md).

(One fresh Opus reviewer with tools, standard and adversarial questions. It ran the old and the new script side by side with `--apply` in sandboxes. Condensed from its report.)

No blocker and no major. Seven minors, two older than the delta.

1. The store alert repeats: a run that never asks for the store drops it from the floor state. Four days of a daily run and a floor check gave four alerts.
2. A delete error in the same run hides the broken store: the alert names only the first path, and "/" sorts first.
3. The alert is cut at 200 characters, which removes "Permission denied" with a real path.
4. A `gitdir` file full of NULs lets a repo go while a live worktree outside uses it. Nothing was lost: the restore from the tar worked.
5. `mktemp_shell_gate` now also keeps a HEAD that only `refs/stash` or `refs/kipi-salvage` holds. Less cleaning, never a loss.
6. Same in the old script: a submodule whose name is `worktrees/sub` passes the ONE_DOWN check. Contrived.
7. If the alert script fails, the run exits 1 each time until one goes out. This matches the spec.

What it ran: 11 selected tests on clean copies, 10 mutants, 14 layouts on both versions, and the alert, restore and mixed-failure cases. No layout loses bytes.

After the review, 1 to 4 were fixed, each with a mutant that turns a named test red: only a save that worked forgets the store, the store is named first, the cut is at 400, and a damaged `gitdir` keeps the repo. All four make the script keep more or say more. 5 and 7 are as intended, 6 is rejected as contrived.

VERDICT: APPROVE
