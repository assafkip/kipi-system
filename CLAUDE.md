# Q Entrepreneur OS

@q-system/CLAUDE.md

## Project Structure
Rule-ID: RULE-2026-12-23-SECPAGE
Enforced by: q-system/.q-system/tests/test_claude_md_commands_resolve.py
- `docs/SECURITY.md` - What this repo protects and from whom. Read it before changing a hook, a guard, a workflow or the updater
- `plugins/` - Plugin groups: kipi-core (every instance), kipi-ops (GTM), kipi-design (UI). `.claude/agents/` - Agent definitions. `.claude/rules/` - Path-scoped instructions. `q-system/` - Core OS (canonical/, marketing/, methodology/, output/, my-project/, memory/)

## Conventions
Rule-ID: RULE-2026-12-25-SMALL-CONV
Enforced by: q-system/.q-system/tests/test_small_change_rule.py
- No filler phrases ("leverage," "innovative," "cutting-edge," "game-changing"). When something fails because an LLM misinterpreted instructions, the fix must be a deterministic script or code change
- For any task involving more than a single file edit, state the planned approach and wait for OK. When fixing identified issues, fix what was flagged and the same fault everywhere else, and answer each place. No other scope expansion.
- Keep each PR under 300 changed lines, tests counted; a bigger ticket lands in parts (`.claude/rules/small-changes.md`), written as `- [ ] Part 1: <outcome; its files; its check>` lines under `**Parts:**` in the ticket's Definition of Ready, never under "Not doing". Never read or search files outside the current project directory without stating which directory and why
- All product/system changes use the PRD template at `q-system/marketing/templates/prd.md`

## Commands
Rule-ID: RULE-2026-12-26-CMDLIST
Enforced by: q-system/.q-system/tests/test_claude_md_commands_resolve.py

- `/q-morning` - The day brief: one Slack message whose sections are today's calendar and the mail needing an answer (`SECTIONS` in `morning-brief.py`), then the optional ones REGISTERED in `OPTIONAL_SECTIONS`: his consulting book, GroupMe waiting on him, terms he does not know, and the Notion board. Registration is what adds a section, not installation: `notion_board.py` sits in the same directory, unregistered, and renders none; a registered module whose file is absent or that reports itself off also renders no section at all. What is owed today and which overnight jobs failed are still COLLECTED and never render to him: they are engineering signal, and `engineering_route.py` files ONE line per DEGRADED section into Sana's Linear triage, nothing for a healthy one (`founder-notifications.md`, 2026-08-10). It no longer runs itself: `com.kipi.morning-brief` (07:40) and `com.kipi.morning-brief-deadman` (polls every 30 min, alarms once nothing has landed by its 09:00 `DEADLINE_HOUR`) were retired 2026-09-11, so this command is the only way a brief is produced and nothing reports a missing one (both plists renamed `.retired-2026-09-11` in `~/Library/LaunchAgents`, neither label loaded, last receipt `~/.config/kipi/morning-brief-last.json` dated 2026-09-11T07:40). A section that could not be read says COULD NOT READ, never "nothing". The 9-phase agent pipeline it replaced is RETIRED (decisions.md RULE-2026-08-30-A)
- Debrief: the q-debrief command was removed in 69bf969d. Saying "debrief" or describing a conversation just had triggers the user-scope `founder-debrief` skill
- `/q-calibrate` - Update canonical files. `/q-create` - Generate specific output (talk tracks, emails, slides, decks). `/q-market-*` - Marketing system commands
- `/q-plan` - Review and prioritize actions. `/q-engage` - Social engagement mode
- `/q-draft` - Ad-hoc output generation. `/improve` - the inverse: critique an outside idea against what this system already has; runs `plugins/kipi-core/skills/improve/scripts/improve_ground.py` first (`already-built` names the file or lesson, `adopt`, or `skip` when the roadmap classifier says what-to-build), corpora via `KIPI_LESSONS_CORPORA` each reported read / missing / unreadable; on demand only
- `/q-wrap` - Evening health check. `/q-handoff` - Session continuity. `/q-research` - Anti-hallucination research mode
- `/wiring-check` - End-of-task gate: verify every change is connected end-to-end. Full rule in `.claude/rules/wiring-check.md`
- `/say` - Synthesize the previous assistant response to a stable mp3 via OpenAI TTS. Autoplays locally in a new Terminal window (mpv) so your keys drive speed/seek/pause; over SSH, without mpv, or with `--no-play` it just prints the play command. Manual replay: `mpv ~/.config/kipi/say-last.mp3` (or `say-play`). Over SSH: `ssh <mini> 'cat ~/.config/kipi/say-last.mp3' | mpv -`. `/say stop` clears stray playback.

## Build and Test
- Build daily schedule: `python3 q-system/marketing/templates/build-schedule.py <json> <html>`
- Audit morning routine: `python3 q-system/.q-system/audit-morning.py q-system/output/morning-log-YYYY-MM-DD.json`
- Audit instruction budget: `python3 q-system/.q-system/scripts/instruction-budget-audit.py`
- Develop with plugins: `kipi dev` (loads all 3 plugin groups)
