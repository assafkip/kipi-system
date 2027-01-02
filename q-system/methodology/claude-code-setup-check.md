# Claude Code setup check

For an agent. Use this file to compare the Claude Code setup you are running in with the way Boris Cherny, who created Claude Code, uses it. The output is a short report: what matches, what does not, and the smallest fix for each gap.

- Source: [Boris Cherny's 12-part thread, 2026-12-23](https://x.com/bcherny/status/2135821781680509089).
- Commands and limits: checked the same day against the [Claude Code docs](https://code.claude.com/docs/llms.txt) and Claude Code 2.1.357.
- To run it, the user says: `Read q-system/methodology/claude-code-setup-check.md and check this repo's setup against it.`

## Rules for the check
1. **Read only.** Run the checks, report, and stop. Change settings or files only after the user picks a fix.
2. **Evidence or UNKNOWN.** Every verdict cites a command result, a file, or the user's answer. If you could not look, the verdict is UNKNOWN, never PASS.
3. **Names, not values.** MCP configs and URLs can hold keys. Report server names and statuses only.
4. **The user's rules win.** Boris says there is no one-size-fits-all approach. If a local rule deliberately does the opposite, the verdict is CHOICE. Cite the rule and move on.
5. **Ask once.** Collect everything only the user can answer and ask it in one message at the end.

Verdicts:
- **PASS**: matches, with evidence.
- **GAP**: does not match, and nothing says that is on purpose.
- **CHOICE**: does not match, on purpose. Cite the rule or the user's answer.
- **N/A**: the plan, platform or repo type rules it out.
- **UNKNOWN**: you could not check it. Say what would settle it.

## Step 0: know where you are running
```bash
claude --version
echo "cloud session: ${CLAUDE_CODE_REMOTE:-false}"
git rev-parse --show-toplevel
git remote -v | sed -E 's#//[^@/]*@#//#'   # a remote URL can hold a token
```

- In a cloud session, `~/.claude` is not the user's own. Mark checks that read it UNKNOWN.
- Ask which plan the user is on if you do not know. It decides these:
  - Projects: public beta on Pro, Max, Ultra, Team and Enterprise. Pro, Max and Ultra are a gradual rollout with a waitlist.
  - Claude Tag, managed Code Review and PR Steward: Team and Enterprise only.
  - Scheduled tasks and `/code-review`: available on individual plans too.

## Part A: checks you can run
### 3. Auto mode is on
**What Boris does:** uses auto mode for everything. A second Claude decides whether each tool call is allowed, so work runs longer without prompts. When it blocks something it should not have, he uses `/permissions` to allow it once or from then on.

**Check:**
```bash
for f in ~/.claude/settings.json .claude/settings.json .claude/settings.local.json; do
  [ -f "$f" ] && echo "$f: $(jq -r '.permissions.defaultMode // "unset"' "$f")"
done
claude auto-mode config | jq 'map_values(length)'
```

**PASS when:** sessions actually start in auto mode, and no settings file sets `disableAutoMode`.

**Traps:**
- A project value outranks the user value. With `auto` in `~/.claude/settings.json` and `acceptEdits` in the repo, terminal sessions in that repo start in `acceptEdits`.
- `auto` written in a repo's `.claude/settings.json` or `.claude/settings.local.json` has no effect. It belongs in `~/.claude/settings.json`.
- `claude -p` does not start in auto mode by default. Scripts pass `--permission-mode auto`.

**Fix:** set `permissions.defaultMode` to `auto` in `~/.claude/settings.json` and remove a conflicting value from the repo. For repeat false blocks, add an `autoMode.allow` entry. In the desktop app `/permissions` has no Auto mode tab, so edit the `autoMode` block in `~/.claude/settings.json`.

### 4. Claude can verify its own work
**What Boris does:** gives Claude an end-to-end way to test, such as the iOS simulator, the Chrome extension, or a Docker container running the service. He puts the steps in a skill named `verify` under the relevant `.claude/skills/` folder. A repo can hold several, nested by area. He calls this the one tip that is as relevant as it was a year ago.

**Check:**
```bash
git ls-files | grep -E '(^|/)skills/(verify|run-[^/]+)/SKILL\.md$' || echo "no verify or run skill in this repo"
ls ~/.claude/skills 2>/dev/null | grep -x verify
```

Then open each one you find and run its steps once.

**PASS when:** a verify skill exists for each part of the repo that ships behavior, and its steps ran just now with real output. A file that exists but fails is a GAP.

**A good verify skill has:** the folder to run from, the build command, ways to try to break the change, and an instruction to report what was run and what it showed, including the error if the build failed. Boris's own example fits on one screen.

**Not a PASS by itself:** the built-in `/verify` command, unit tests, or a type check. They help, but the repo-specific recipe is what this item asks for.

**Fix:** run `/verify` or `/run-skill-generator` once. Either can record the recipe it worked out. A project or personal skill named `verify` also gets run before each commit, except for changes to docs or tests. A `verify` skill inside a plugin does not get that, so if the repo keeps its skills in plugins, say so in the report and let the user choose the location.

### 7. Claude has the tools the user works with
**What Boris does:** gives every session the tools his team uses, including GitHub, Datadog, Slack, BigQuery and Google Docs. When Claude makes a wrong call, he asks what context it was missing.

**Check:**
```bash
claude mcp list
[ -f .mcp.json ] && jq -r '.mcpServers | keys[]' .mcp.json
gh auth status 2>&1 | grep -E 'Logged in|not logged'
```

**PASS when:** code host, error or log source, team chat, data store, docs and issue tracker each have a connected route, by MCP or by CLI. Skip categories the user does not use.

**Also flag:**
- Servers that fail, need sign-in, or connect without loading tools.
- Two servers for the same service.
- Servers nobody uses. `/context` shows what fills the window.

**Fix:** `claude mcp add --scope project` for tools the whole repo needs, or a claude.ai connector for the user's own accounts.

### 8. Principles are written down in the repo
**What Boris does:** has started keeping `docs/PRODUCT.md`, `docs/DESIGN.md` and `docs/SECURITY.md` in his repos, so Claude builds the team's way and not the way it assumes a product works. The threat model matters most. Without one, Claude can assume the worst and be too conservative.

**Check:**
```bash
ls docs/PRODUCT.md docs/DESIGN.md docs/SECURITY.md 2>&1
git ls-files | grep -iE '(product|design|security|threat|principles)[^/]*\.md$'
grep -nE 'PRODUCT|DESIGN|SECURITY|principles|threat' CLAUDE.md AGENTS.md 2>/dev/null
```

**PASS when:** all three topics are covered and `CLAUDE.md` or `AGENTS.md` points to them. Other file names are fine.

**The security file answers:** what is being protected, from whom, what is explicitly not a concern, and where the trust boundaries are. A list of secure-coding rules is not a threat model.

**Fix:** draft the missing file from the code and past decisions, mark every guess as a guess, and have the user correct it.

### 9. Review, stewarding and approvals are automated
**What Boris does:** lets Claude do most code review, most stewarding (fixing tests, builds and review comments until a PR can land), and most approvals. He runs reviews in CI. `/code-review` with an effort level does the same inside a session, and low effort is the cheap, fast option.

**Check:**
```bash
grep -lE 'claude-code-action|claude -p|code-review' .github/workflows/*.y*ml 2>/dev/null
ls REVIEW.md .claude/approvals.yml 2>&1
gh pr list --state merged --limit 10 --json number,reviews,statusCheckRollup \
  --jq '.[] | "\(.number) reviews=\(.reviews | length) checks=\(.statusCheckRollup | length)"'
```

Zero GitHub reviews does not prove there was no review. Some setups post a comment or a status check. Open two merged PRs and look.

**PASS when:** all three have an answer.
- Review: every PR gets one without a person asking.
- Stewarding: failing checks and review comments get picked up without a person asking.
- Approval: a written rule says what Claude may approve and what a person must.

**Fix:** on any plan, use `/code-review` for review and `/ship` or `/steward` for stewarding. The user types `/ship` and `/steward`; an agent does not start them. On Team or Enterprise, see [Claude Ship](https://code.claude.com/docs/en/claude-ship.md). Put review-only rules in a short root `REVIEW.md`.

**Worth copying from [the team's review write-up](https://claude.dev/blog/solving-code-review-at-anthropic/):** verify before the PR exists, answer every finding, step back after three rounds, review only the diff in later rounds, and scale human approval by risk.

### 5. Maintenance runs on a schedule
**What Boris does:** uses routines every week for dead code, fuzzing for crashes, inlining shipped experiments, flaky tests, CI speed, bundle size and stale docs. The docs now call these scheduled tasks. The command is `/schedule`, and `/routines` still works.

**Check:** use `/schedule list` for cloud tasks. If you cannot run it, ask the user to open `claude.ai/code/routines`. Then look for local equivalents:
```bash
grep -lE '^\s*-?\s*(schedule|cron):' .github/workflows/*.y*ml 2>/dev/null
crontab -l 2>/dev/null | grep -v '^#'
launchctl list 2>/dev/null | grep -v 'com\.apple'   # macOS
```

**PASS when:** recurring upkeep that applies to this repo has a job, and its last run succeeded. A job that exists but fails every night is a GAP.

**Fix:** pick the one upkeep task people keep doing by hand and ask Claude to schedule it. A plain sentence is enough.

### 2. Work can run in the cloud
**What Boris does:** moved all his work to cloud sessions about six months ago. No open laptop, no worktree cleanup, no crashes from too many parallel processes. Local is only for local-only tasks, such as debugging wifi or cleaning a disk.

**Check:** the question is what would break if this repo opened in a cloud session. Only what is committed goes along.
```bash
git worktree list | wc -l
ls ~/.claude/skills ~/.claude/agents ~/.claude/commands 2>/dev/null
grep -nE '/Users/|/home/|~/' .claude/settings.json .mcp.json CLAUDE.md 2>/dev/null
```

These do **not** reach an Anthropic-hosted cloud session:
- `~/.claude/CLAUDE.md`, and personal skills, agents and commands.
- Plugins enabled only in user settings.
- MCP servers added at local or user scope.
- `allow` rules in the repo's `.claude/settings.json`. Its hooks, `deny` and `ask` rules do carry over in a session with one repository.

**PASS when:** the repo's rules, skills, hooks and servers are committed, dependencies install from a setup script or a SessionStart hook, and one real task has finished in the cloud.

**CHOICE is common here:** work that needs local files, local devices or a signed-in browser stays local.

**Fix:** move what the repo depends on into the repo. Then run one small task with `claude --cloud "<task>"` and fix what breaks.

## Part B: checks about habits
You cannot fully measure these from files. Use the evidence listed, then ask the user.

### 1. One place to steer from
**What Boris does:** does about 95% of his work in Projects and 5% in Tag, in Slack. He keeps a few Projects going, gives each a big task, and Claude runs the subagents and comes back when it needs him. He rarely uses the CLI now, though many colleagues still prefer it.

**Evidence:** many worktrees or sessions on one repo, or the user relaying messages between sessions.

**Ask:** "How many sessions do you switch between on a normal day, and does one of them coordinate the others?"

**PASS when:** one place shows what is running and what is waiting on the user. A Project, a coordinating session or a working queue all count.

**Fix:** create a Project from the Code tab in the desktop app and give it one task that is bigger than a session.

### 6. Prompts state the goal, not the steps
**What Boris does:** prompts the way he would brief a coworker. His weak example lists each step and hands the list back for approval. His strong one asks for the root cause of every flaky test, points to the CI data, asks for thoroughness, and sets a weekly rhythm.

**Evidence:** read the standing prompts, meaning `CLAUDE.md`, rules, skills, agent files and scheduled prompts. Look for step lists that exist because an older model needed them. `/doctor prompt-audit` can help.

**PASS when:** they give the goal, where the data is, how thorough to be and what done looks like. Steps stay only where order matters for safety or correctness.

**Fix:** rewrite one over-specified prompt as goal, data source and finish line, then compare the results before changing more.

### 10. Optimization has a number and a loop
**What Boris does:** hands Claude measurable targets, such as 90th percentile CI time under 5 minutes with weekly tuning, or a page load under 500 ms with repeated testing until it gets there. He pairs this with item 4, so Claude can profile and test the result.

**Evidence:** a target number in the repo or a schedule, and a command that measures it.
```bash
gh run list --limit 20 --json name,startedAt,updatedAt,conclusion
```

**PASS when:** at least one thing the user finds slow has a target, a measuring command and a job that keeps it there.

**Fix:** measure the slowest thing the user waits on, propose a target, and iterate until the measurement meets it.

### 11. Claude explains with visuals
**What Boris does:** asks for interactive artifacts and videos to understand new codebases and complex systems, asks follow-up questions, and shares them in code reviews and design discussions.

**Evidence:** artifacts, diagrams or walkthroughs linked from PRs or docs.

**PASS when:** the last large change came with something visual the user could question.

**Fix:** build one interactive artifact for the part of the system the user finds hardest to picture.

### 12. The asks are big enough
**What Boris does:** asks for things he thinks are too hard. Not one test but all of them, kept fixed. Not one bug but the whole feedback queue, each fix verified. Not one component but the full system, with the user consulted on the key architecture decisions. If it fails, he tries again in a month or two.

**Evidence:** tasks marked "Claude can't do this", and which model they were last tried on.

**Ask:** "What do you no longer ask Claude for, because it failed before?"

**PASS when:** failed asks are kept in a list with the model and date, and retried on newer models.

**Fix:** take one item from that list and try it again now, with item 4 in place so the result can be checked.

## Order for fixing gaps
Boris does not rank the tips, beyond singling out item 4. This order is this file's own, based on what depends on what:

1. **Item 4, verify.** Items 5, 9, 10 and 12 all produce work that someone has to check.
2. **Item 3, auto mode.** Unattended work stalls on prompts without it.
3. **Items 7 and 8, context.** They improve every later run.
4. **Items 2, 5 and 9.** Move work to the cloud, a schedule and automated review.
5. **Items 1, 6, 10, 11 and 12.** Habits, once the base holds.

## Report format
Use a list, not a table. Keep each item to three lines.

```text
Setup check: <repo>, <date>, Claude Code <version>, <surface>, <plan>

Matches: <n> PASS. Gaps: <n>. On purpose: <n> CHOICE. Not applicable: <n> N/A. Not checked: <n> UNKNOWN.

3. Auto mode: GAP
   Evidence: <command and result, or file and line>
   Fix: <one action, with the exact command or file>

(repeat for all 12, gaps first in the fixing order above)

First fix: <one action>
Questions for you: <one short list, or none>
```

## Keeping this file current
Product names, plan limits and commands change. If a command here fails, or the file is more than about three months old, look the topic up in the [docs index](https://code.claude.com/docs/llms.txt) before giving a verdict, and say in the report which line was out of date.
