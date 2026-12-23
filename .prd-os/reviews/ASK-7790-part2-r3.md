# Third review of the follow-up (ASK-7790), standard and adversarial

Delta 0facdaf60..a763a4775, by two fresh Opus reviewers with tools. Condensed from their reports by the author.
Both ran the real script in sandboxes that removed themselves. Both verdicts: REQUEST CHANGES.

## Majors
1. Both reviewers. `_off_machine_remotes` / `held_objects` / `_held_pack`: the address of a remote is judged as it is now, but its refs can come from an earlier local address. `git clone -s <temp folder> ~/projects/foo`, then `git remote set-url origin https://...` with no fetch: the folder goes, its pack is not saved, the unpushed commit is nowhere. A second remote with a local pushurl does the same. With a plain clone the copy lives on only as a stale ref, until a prune. Third form of the round 2 blocker. No fleet repo has this history today. ede05bb5b saved the pack.
2. Both reviewers (standard: minor). `_unheld_tags` loads the full text of every unheld object before it looks at the type. A 0.69 MB pack with 354 MB of contents: 926 MB peak, 42 MB before.
3. Adversarial. `prove()` drops the names, and with them the text of an unpushed annotated tag. The reaper branch calls it that way. No effect on the janitor's own path.

## Minors
4. This machine's short name, its LAN address, `http://0` and two IPv6 spellings count as another machine.
5. A store with no write permission gives one `skip-unsaved` per folder, not the one state of item 37.
6. A save tar is reused for the same path and saved files although its list of names differs. Older; tag text makes it matter more.
7. With 0 bytes free the `contents` line cannot be written and the run stops before the delete.
8. Beside a clean linked `wt/`, loose files in a `tmp.XXXX` go at 7 days with no save. Older, same as main. The text of item 40 says "has the proof".
9. A tar cut short raises EOFError and stops the run. Older. A killed run leaves an empty `janitor-idx-*`.
10. `.envrc`, `.netrc`, `id_ecdsa`, `*.pfx` are not on the list of secret names.

## Closed from round 2
The shapes around `wt/`, `.rev`, newline names, short index, fifo, annotated tag on the janitor's own path. A restore of a pack with five kinds of tags: 0 of 56 objects missing. In 12 states of the save store no folder went without its save.
