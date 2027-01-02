---
name: verify
description: Prove a kipi-system change works by running the real thing, after the tests pass and before calling it done. Use for a changed hook, script, workflow check, rule, or updater, and when asked to verify, prove or double-check a change here.
---

# Verify a kipi-system change

Tests show the code does what its author expected. This shows the running system does what was asked.

## 1. Say what would prove it

Write one line before running anything: "This works if X happens, and is broken if Y happens." If no output could show Y, pick a different check.

## 2. Run the real thing

Work in a scratch folder, never in a live project.

- **Hook:** make a scratch project with `mktemp -d` and `git init`. Pipe a real event to the changed file, the way Claude Code does: `python3 <hook> < event.json`, with `CLAUDE_PROJECT_DIR` set to the scratch project. Exit 2 is a refusal, exit 0 is a pass. Then read `.claude/settings.json` and confirm it calls this same file. A hook nothing calls passes every test.
- **Script:** run it with the arguments its real caller uses. Find the caller first with `git grep`.
- **Pull request check:** run the same line `validate.yml` runs, with `origin/main` as the base.
- **Updater or anything that syncs:** use the updater's own preview, `bash kipi-update.sh --dry-run`, in a call of its own, and read what it would REMOVE. Never run it for real as a check.
- **Rule or skill text:** confirm the copy that loads is the copy you edited. Plugins load from the installed copy, not from this repo's `plugins/`.

## 3. Try to break it

Do at least two, and always the first:

- Give it the exact bad input it exists to catch. It has to refuse.
- Give it the nearest good input. It has to pass.
- Give it nothing: an empty file, a missing file, a base commit that does not exist. It has to say it could not check, not pass.
- Run it twice. The second run changes nothing.
- Run it from another folder, and with `HOME` pointing at an empty folder. This is how a cloud session runs it.

## 4. Report proof, not opinion

- The command, its exit code and the line that shows the result. Copy it from the output.
- What was not checked, and why.
- "The tests pass" is not proof. Neither is reading the code.

If the bad input got through, the change is not done. Fix it, and add that input to the test file.

## Clean up

Remove only the scratch folder you made. `git status --short` shows nothing you did not mean to change.
