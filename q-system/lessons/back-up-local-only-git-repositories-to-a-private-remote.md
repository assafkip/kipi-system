---
id: back-up-local-only-git-repositories-to-a-private-remote
kind: methodology
title: Back Up Local-Only Git Repositories to a Private Remote
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Local git history that has never been pushed anywhere exists on a single disk and is lost if that machine fails. Audit for it from time to time and push anything at risk to a private remote.

How to do it:
1. Find candidates. Walk your project directories and identify every folder that is a git repository (it contains a .git directory, or `git rev-parse --is-inside-work-tree` succeeds).
2. Check for remotes. Run `git remote -v` in each repo. An empty result means the repository has never been linked to a remote, so its history exists in only one place.
3. Check for meaningful history. Use `git rev-list --all --count` to confirm there are commits. Skip empty repos, and decide case by case on throwaway repos with very little history. Local-only repos can hold a large amount of accumulated work, sometimes hundreds of commits, so do not assume they are trivial.
4. Scan for secrets before anything leaves the machine. Run a secrets scanner over the full history, not only the working tree, because credentials removed in a later commit are still present in earlier ones. Look for API keys, tokens, passwords, private keys, and populated .env files. If you find something, rotate the credential and rewrite or clean the history before pushing.
5. Create the remote as private by default. Any repository with personal, experimental, or unreviewed content should go to a private repo. Make it public only after a deliberate review.
6. Push all of it. Add the remote and push every branch and tag (for example `git push --all` and `git push --tags`), not just the current branch, so the backup is complete.
7. Verify. Confirm the remote's commit count and branch list match the local repo, and that `git remote -v` now shows the remote.

Tips:
- Script steps 1–3 to produce a list of local-only repos with commit counts, then review that list by hand before pushing anything.
- Repeat the audit periodically, because new local-only repos appear over time.
- Make sure .gitignore excludes local config and credential files before the first push.
