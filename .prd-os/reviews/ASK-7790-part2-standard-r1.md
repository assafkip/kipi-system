1. WHAT I RAN

Everything ran against ede05bb5b in my own sandbox, next to the version on origin/main (blob 229214463) as "old". Nothing in the tree was edited.

- Named tests (-k "git or bare or proven or pytest"): 33 passed, 67 s.
- Data-loss attempts on the new code. None lost work:
  - Bare repo three folders deep, tmp-mkdtemp and tmp-mktemp-shell: saved, then deleted. With its parent at mode 000: kept (skip-git).
  - Dirty worktree two levels down in tmp.X: old deletes it with nothing saved, new keeps it (skip-worktree).
  - Linked worktree the gate vouches for, next to a deeper dirty repo: kept. The vouched worktree alone: deleted, as before.
  - git init --separate-git-dir inside the folder: deleted, and the unsaved file is in the tar.
  - opencode entry with a repo and an unsaved file: kept while new, then deleted, and the file is in the tar.
  - pytest-3 under T/pytest-of-*: saved, deleted.
- Repo in one temp folder, its worktree in another, two runs: old removes both, new keeps both. The spec states this limit, so it is not a finding.
- "Kept forever" attempts, old against new: see the finding.
- Read-only measurement of the real user temp folder (no janitor run): 155 tmp-mkdtemp folders, 1 would be saved, 4 unreadable. 439 tmp-mktemp-shell folders, 38 pass the old gate and would be saved once they are 7 days old, about 5.9 MB compressed. No git-holding folder was over 50 MB.
- Real salvage store: 202 scratch tars, 25.6 MB of the 200 MB share. The configured folder on /Volumes/Storage is not there now, so saves go to the internal disk, where the share applies.

2. FINDINGS

- major, q-system/.q-system/scripts/disk_janitor.py:2335 (rules at 1699, 1716, 1750; the limits that keep the folder at 1190, 1361, 1366, 1511)
  A temp folder that holds git and cannot be saved now stays forever. The old code deleted it. No script takes it afterwards; the summary names some of them (not the unreadable ones). The proof compares the raw files inside .git, and a pack file is never a blob on a remote, so even a clean, fully pushed clone counts as "no remote holds". Four ways to hit it, each run on old and new:
  a. Clean clone, every commit pushed, 51 MB pack. In T/tmp.X at 8 days (tmp-mktemp-shell) and in T/tmpXXXX at 30 h (tmp-mkdtemp): old deletes, new says skip-too-large-to-save, and says it again 30 days later. Deleting it would lose nothing. A full clone of kipi-system (58 MB of packs) or consulting (455 MB) would be over the limit.
  b. The 200 MB scratch share is full. A tiny fixture repo in T/tmpfixture1, 30 h old: old deletes, new says skip-unsaved. The spec says nothing prunes that store, and these three rules now add to it. It also stops the rules that were already on the proof: after four leaked 40 MB fixtures, a 45 MB ask-9999 ticket folder was kept (skip-unsaved); with no leaks it was deleted.
  c. A fixture repo with a .env in it: old deletes, new says skip-secret.
  d. A fixture repo with one mode-000 file: old deletes, new says skip-unreadable.
  Steps for (a): make a repo under JANITOR_HOME/projects with a 51 MB random file, publish it to a bare repo and fetch, then git clone --no-local that bare repo into T/tmp.PushedCl1/c, set all mtimes 8 days back, run --apply --rules tmp-mktemp-shell.
  Steps for (b): git init and commit one small file in T/tmpfixture1/repo, set mtimes 30 h back, put a 200 MB scratch__x.tar.gz in JANITOR_HOME/.local/state/kipi/worktree-salvage, run --apply --rules tmp-mkdtemp.
  How likely: I found no example of (a) or (c) in the real temp folder today. (b) is a matter of time, because the store only grows; I did not get a reliable fill rate.
  The "Limit, stated" line of Part two names only the two-folders case, not these.

I found no path where the new code deletes git work that nothing else holds.

VERDICT: REQUEST CHANGES
