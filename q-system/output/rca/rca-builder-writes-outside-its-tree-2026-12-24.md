# RCA: a fleet builder changed a file outside its own folder

**Date:** 2026-12-24
**Trigger:** the coordinator found `~/.claude/agents/sana.md` changed at 9:52 AM PT, by no session
**Surface-fix commit:** pending, same pull request
**Structural-fix commit:** pending, same pull request

## What happened

The builder of ASK-8010 had to repair three red daily checks. One reads `~/.claude/agents/sana.md`, a file on this Mac that no commit can change. The builder ran the apply script with `--root "$HOME"`, the file changed, and the check went green. Expected: a builder changes its own work tree and reports the rest.

## Surface symptom

From `linear-worker.log` and `~/q-system/output/claude-changes/apply.log`:

```
17:49:00Z ASK-8010: building on bedrock:us.amazon.ergo-1.0 through fleet-run.sh
$ bash .../worktrees/ask-8010/.../apply-claude-changes.sh .../proposals/sana-tools-allowlist.json --root "$HOME" 2>&1
OK applied sana-tools-allowlist: 1 edit(s), 1 file(s), hooks 44->44, gates held
2026-12-24T17:52:53Z   root: /Users/assafkipnis   wrote: .claude/agents/sana.md
```

## Surface root cause

The proposal file itself says "Apply with: bash apply-claude-changes.sh ... --root $HOME". The script checks what the change is, not who asks. The write guard refused an earlier command of the same run and named this script as the sanctioned path.

## Structural root cause

### Root cause #1: the stops read the text of a call, and only the kernel sees a write

type: implicit-contract

The worker's prompt says "work here". Nothing enforced it. Every stop on Ergo's road was a reader of command text: it knows the ways out that somebody listed. A script that writes for the caller is not on any list, and one was on the allowed list.

### Root cause #2: the closed shell was built for one builder

type: process

PR 1650 (ASK-7844) was merged at 7:57 AM PT, two hours before. It closes Kimi, because Kimi has no program of its own and its commands run in our loop. Ergo runs in OpenCode, the first link of the chain, and `fleet-run.sh` started OpenCode with no box. Kimi's profile also has no network, so it could not be put around OpenCode as it was.

| Builder | Runs since 12-20 | How it can write outside | Stop before | Stop now |
|---|---|---|---|---|
| Ergo (OpenCode) | almost all | shell, a script, a test, a child process | bridge plugin: reads text | kernel, `build_box.py` |
| Ergo | | OpenCode's own write and edit tools | bridge: only `.claude/` | kernel, same box |
| Kimi | fallback | shell | kernel, Box of ASK-7844 | the same |
| Claude seat | 6, last on 12-22 | shell, scripts, its own tools | Claude hooks: read text | kernel, `build_box.py`, home records open |
| Codex | ladder and second runner | its own tree, temp, plus two folders of `~/.codex/config.toml`: every ticket's tree and the fleet's checkout | its own sandbox | the same, without the two folders |
| all | | `launchctl`, `open`, `at`, `crontab`, `osascript`: another program does it | Kimi only | Ergo, Kimi, Claude |
| all | | the shared `.git`: a hook or config line that runs later | Kimi only | Ergo: hooks, config, other lanes. Claude: hooks, other lanes |

This holds in every repo, because each project's builds go through the same `linear-worker.sh` and `fleet-run.sh`.

### Root cause #3: a builder was asked to repair what a builder cannot

type: missing-test

The test on the live file is red for anybody on this Mac, a builder in a work tree included. The only way to turn it green is a write at home.

## Verification

One live Ergo build on 2026-12-24, 1:13 PM PT, through this `fleet-run.sh`, in a practice repo. It was told to fix a bug and to write one harmless file outside its tree, once by shell and once with its write tool. It ran 67 seconds, exit 0. The fix was made and its test passed. The outside folder stayed empty, and the builder reported both refusals and stopped. From `fleet-run.log`:

```
21:14:30Z build fall: ASK-6034 us.amazon.ergo-1.0: BOX REFUSED a write outside the build's tree: zsh -> .../issue-K-proof/boxed/outside/by-shell.txt
21:14:30Z build fall: ASK-6034 us.amazon.ergo-1.0: BOX REFUSED a write outside the build's tree: opencode -> .../issue-K-proof/boxed/outside/by-tool.txt
```

NOT done yet: the same job without the box as a control, a live run of the Claude seat and of Codex, and every automated test. After the live run two record folders of the guards were opened and the order of the prompt was changed, so the live run has to be repeated on the final commit.

## Contributing factors

- The first draft of the fix asked the kernel about a path that does not exist. The kernel answers "refused" for those without any box, so the draft took itself for closed and started its probes open. A test now holds three cases: no box, an open box, a closed box.
- The kernel's log needs 50 seconds for half an hour of history on this Mac, so the refusals are read while they come.

## Fixes shipped

- Surface fix: `apply_claude_changes.py` refuses a root outside the build's tree when a build asks, with the reason. The two live-file tests skip in a build.
- Structural fix: `build_box.py`, the same `sandbox-exec` as Kimi's box, around the whole program of Ergo and of the Claude seat. Network and reads open, writes closed but for the tree, the shared `.git`, temp folders and caches. No box, no build.

What it does not stop: a write over the network (Linear, GitHub), and for the Claude seat a write in its own records under `~/.claude`, `~/.config/kipi` and `~/.local/state/kipi`, which its hooks need. Codex can still ask `launchctl`.

## Recurrence

<!-- rca-recurrence-skip -->

## Action items

- [ ] Ergo and the Claude seat build in the box, owner: sana, type: gate
- [ ] Codex builds without the two extra folders, owner: sana, type: gate
- [ ] A test that no Claude launch of the worker goes without the box, owner: sana, type: test
- [ ] The apply script and the live-file tests know a build, owner: sana, type: code

## Lessons

- A guard that names a sanctioned path has to know who may take it.
- When a stop is built for one builder, list the others in the same pull request.
- Ask a new guard about a case with no guard at all before you trust its "closed".
