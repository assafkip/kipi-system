---
id: back-up-local-only-git-repositories-to-a-private-remote
kind: methodology
title: Back Up Local-Only Git Repositories to a Private Remote
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Local git history that has never been pushed anywhere has only one copy, on one machine. A single disk failure, lost laptop, or accidental delete wipes it out. These repos are easy to miss because they look normal day to day: commits work, branches work, and nothing warns you that there is no remote.

How to find and protect them:

1. Sweep your project folders regularly. For each folder, check whether it is a git repository and whether it has any remotes configured (for example, an empty result from listing remotes).

2. Check for real history. Count the commits. A repo with zero commits needs no backup. A repo with many commits and no remote is your highest priority. A long-lived project can build up hundreds of commits without ever leaving the machine.

3. Scan for secrets before the first push. Run a secrets scanner over the whole history, not just the current working tree. A credential committed and later deleted still lives in older commits and will be uploaded with them. If the scan finds anything, rotate the credential and rewrite or clean the history before pushing.

4. Pick the visibility deliberately. Default to a private remote, especially for personal, experimental, or unreviewed work. Make a repo public only after a deliberate review.

5. Create the remote, add it to the local repo, and push all branches and tags. Pushing only the current branch leaves the rest unprotected.

6. Confirm the push worked. Compare the commit count or latest commit hash between local and remote, then mark the repo as backed up.

7. Make the sweep a recurring habit or an automated check. New local-only repos keep appearing, and this check is cheap compared with losing history that cannot be recovered.
