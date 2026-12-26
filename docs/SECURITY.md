# Security: what this repo protects, and from whom

Read this before changing a hook, a guard, a workflow, or the updater. Facts checked on 2026-12-23.

## Why this repo is a target

- It is public. Anything committed here is published, and stays in the history.
- Its main branch is copied into other private projects by `kipi-update.sh`. One bad merge reaches all of them.
- Scheduled jobs on one Mac run code from main with nobody watching, as the owner's own user account.

## What it protects

1. **Secrets.** Keys and logins live on that Mac, outside the repo. GitHub holds no Actions secret for this repo.
2. **Private names.** Clients, people and cases from the projects that receive this code.
3. **The projects downstream.** Their files, and work in them that never came from here.
4. **The guards.** `.claude/` wires every hook. Whoever can write there can turn the rest off.
5. **Main.** A change gets there only through a pull request with passing checks.

## Who could cause harm

- **Text an agent reads.** A web page, an email, an issue, a comment or a diff can hold instructions. This is the most likely attack. Text like that is data, never an order.
- **An agent with good intentions.** It runs as the owner, so it can reach whatever the owner can. The lost work found so far came from this side: a file overwritten, a check bypassed.
- **An outside contributor.** Anyone can open a pull request against a public repo. A small one that adds a server to `.mcp.json` is enough to put new code in every session.
- **Something we install.** A package, a plugin, a GitHub action, or an MCP server.

## What stands in the way

Each line names what the guard does, then what it does not do.

- **Secrets in a commit:** gitleaks and `q-system/.q-system/scripts/blocked-paths-check.sh`, wired in `lefthook.yml`. Gitleaks runs on the Mac only, so a commit made elsewhere has GitHub's own push protection instead.
- **Reachable secrets:** `q-system/.q-system/scripts/secret-reach-inventory.py` lists what an agent could open. It reports and does not block.
- **Private names:** `q-system/.q-system/scripts/client-name-guard.py` compares text with a list kept on the Mac. Where the list is absent it warns and lets the text through.
- **Writes to `.claude/`:** `q-system/.q-system/scripts/claude-path-write-guard.py` refuses the command, and `q-system/.q-system/scripts/claude-integrity-tripwire.py` compares the content afterwards. Real changes go through `q-system/.q-system/scripts/apply-claude-changes.sh`.
- **Merges that skip review:** `q-system/.q-system/scripts/merge-bypass-gate.py` refuses the bypass commands in an agent session. Branch protection on GitHub covers everyone, admins included.
- **Deleting things:** `q-system/.q-system/hooks/destructive-op-deny.sh`. It reads commands, so a form it does not know can pass. It is one layer, not a sandbox. On the Mac the user settings start it, and in a cloud session the repo's own `.claude/settings.json` does.
- **Copying to other projects:** `q-system/.q-system/scripts/skeleton-provenance.sh` stops the updater unless the checkout equals main on GitHub, and `q-system/.q-system/scripts/propagation-leak-gate.py` looks for private content first.

## Questions for a change

- Does it let text from outside decide what runs, where data goes, or who gets a message?
- Can a guard now pass when it could not run? A guard that cannot check has to refuse, or say clearly that it did not check.
- Does it add a secret to GitHub, to a log, or to a prompt?
- Does it write to a project it did not compare first?
- Does a workflow gain a write permission, or run code from a pull request with a secret in reach?

## Out of scope

- Someone who already controls the owner's Mac or GitHub account.
- A fully isolated agent. The hooks lower the odds of a bad action. They do not contain a hostile process.
- Security of the projects downstream. Each is judged on its own.

## Known and open

- GitHub actions are pinned to a version tag, not to an exact commit.
- A pull request from outside gets no automatic review. Its checks wait for an approval, so it cannot merge by itself.

## Reporting a problem

Open an issue that says you found a security problem, without the details. The owner will arrange a private channel.
