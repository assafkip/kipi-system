# Q Instance Commands

> These are conventions for interacting with the Q Entrepreneur OS. Use them as natural language triggers -- they tell Claude which mode to enter and what to do.
>
> **CRM note:** Workflows below reference "Notion" as the CRM. If your instance uses Obsidian (`crm_source: obsidian` in founder-profile.md), the agent pipeline reads/writes local markdown instead. The commands and workflows are the same -- only the data layer differs.

| Command | Purpose | Mode |
|---------|---------|------|
| `/q-begin` | Start a new session. Claude reads all canonical files first to load current state. | — |
| `/q-status` | Report current state from `my-project/progress.md`. Quick snapshot of where things stand. | — |
| `/q-calibrate` | Enter Calibrate mode. Update canonical files based on new information, feedback, or market changes. **Post-edit ripple check enforced:** after every canonical edit, run `changelog-write.py` then `ripple-verify.py`. See Post-Edit Ripple Check below. | CALIBRATE |
| `/q-create [type] [audience]` | Enter Create mode. Generate a specific output (talk track, email, slide text, diagram, memo) for a specific audience. | CREATE |
| `/q-debrief [person]` | Enter Debrief mode. Use the structured debrief template to process a conversation. Includes 12 strategic implications lenses, market intelligence routing, and **Design Partner Conversion** (mandatory for practitioner/CISO calls - produces copy-paste message to convert conversation into trial). **Highest-priority workflow.** | DEBRIEF |
| `/q-plan` | Enter Plan mode. Review relationships, objections, and proof gaps. Propose prioritized next actions. | PLAN |
| `/q-draft [type] [audience]` | Generate an ad-hoc output to `output/drafts/`. For one-off emails, DMs, talking points. Ephemeral. | CREATE |
| `/q-ingest-feedback [file]` | Process a feedback file from `q-system/output/`. Extract objections, resonance phrases, competitive intel, market intelligence, and contact context into canonical files. Also evaluates for market intelligence (problem language, category signals, objection previews, competitive intel, buyer process, narrative validation) and routes to `canonical/market-intelligence.md`. | CALIBRATE |
| `/q-checkpoint` | Save current canonical state. Verify all files are consistent. Log to `my-project/progress.md`. | — |
| `/q-end` | End session. Auto-runs `/q-checkpoint` first, then summarizes all changes. | — |
| `/q-sync-notion` | Sync local files ↔ Notion CRM. Push new contacts/interactions/pipeline changes to Notion. Pull follow-up date changes and status updates from Notion back to local files. | CALIBRATE |
| `/q-morning` | The one-message day brief (`morning-brief.py`): today's calendar, mail needing an answer, and the registered optional sections. See below. | — |
| `/q-engage` | LinkedIn engagement mode. Proactive: generate daily hitlist from Notion targets. Reactive: user shares post screenshot → comment suggestions + auto-log to Notion. See workflow below. | CREATE |
| `/q-content-intel` | Content intelligence. Scrape own content across all platforms (Chrome for LinkedIn, canonical Reddit tooling (reddit-build-radar) for Reddit, RSS for Medium/Substack, Apify for X only). Analyze what works vs. doesn't. Update `canonical/content-intelligence.md`. Cross-reference themes against `canonical/market-intelligence.md` to check if our content topics align with what the market is discussing. Score drafts before publishing. | CALIBRATE |
| `/q-investor-update` | Draft a milestone-triggered investor update email for the full VC list. Pulls pipeline, recent wins, metrics. Batch send-ready. | CREATE |
| `/q-market-plan` | Weekly content planning. Reads theme rotation + editorial calendar. Generates this week's plan. Creates Notion entries in Content Pipeline + Editorial Calendar DBs. | CREATE |
| `/q-market-create [type] [topic]` | Generate marketing content. Types: linkedin, x, medium, substack, one-pager, outreach, deck, follow-up, reddit, investor-update. Reads canonical files + templates + NotebookLM. Runs guardrails. For deck/one-pager, generates via Gamma MCP. See workflow below. | CREATE |
| `/q-market-review [file]` | Validate content against `marketing/content-guardrails.md`. PASS/FAIL with specific fixes. | — |
| `/q-market-publish [file]` | Mark content published. Update Content Pipeline DB status. Log to `memory/marketing-state.md` publish log. | — |
| `/q-market-assets` | Refresh all reusable assets in `marketing/assets/` from canonical files. Flag stale items. Flag Gamma decks needing re-generation. Update Asset Library DB. | CALIBRATE |
| `/q-market-status` | Quick snapshot: Content Pipeline counts, cadence progress, asset health, Gamma deck status. | — |
| `/q-wrap` | Evening wrap. 10-min end-of-day system health check. Closes open loops, catches missed debriefs, previews tomorrow. | — |
| `/q-handoff` | Session handoff. Generates context note for next session. Run before ending or when context is running low. | — |
| `/q-reality-check` | Challenger mode. Stress-tests current positioning, claims, and assumptions against evidence. | — |
| `/q-research [topic]` | Anti-hallucination research mode. Every claim must cite a source (local file, web search snippet, named paper). Uses a 4-level cascade: local files first, then search snippets, then full page fetch, then Scholar Gateway. Token-budgeted (5 searches, 3 fetches max per question). Say "exit research mode" to return to normal. | — |

## Usage Notes

- **`/q-morning` starts the day with one brief message.** It does not checkpoint the previous session or catch missed debriefs; those steps belonged to the retired pipeline (RULE-2026-08-30-A).
- **Debriefs happen automatically.** Paste a conversation transcript and Claude auto-runs `/q-debrief`. No command needed.
- `/q-begin`, `/q-end`, and `/q-checkpoint` still work if you want to use them manually, but they're no longer required.
- **`/q-draft` vs `/q-create`:** Use `/q-create` for structured deliverables (talk tracks, workflow packs). Use `/q-draft` for one-off outputs (specific email, DM, talking points for a meeting).
- **`/q-ingest-feedback [file]`** expects a file in `q-system/output/`. Place the file there first.
- **Modes are not sequential.** Switch freely. You can `/q-debrief` then immediately `/q-plan` then `/q-create`.

## Post-Edit Ripple Check (ENFORCED for /q-calibrate and /q-debrief)

After every canonical file edit during calibrate or debrief:
1. Run `python3 q-system/.q-system/scripts/changelog-write.py <file> <workflow> "<summary>" --source "<source>"`
2. Read the `ripple_targets` from stdout JSON
3. For each target: read the file, check if the edit creates an inconsistency, update if needed
4. After all edits: run `python3 q-system/.q-system/scripts/ripple-verify.py q-system/canonical/changelog.md YYYY-MM-DD`
5. Exit 0 = done. Exit 1 = surface missing targets to founder (soft gate). Do NOT block completion.

## Example Flows

### After a VC meeting:
1. `/q-debrief [VC name]` - process the conversation
2. `/q-calibrate` - update canonical files if positioning shifted
3. `/q-draft email [VC name]` - draft follow-up email

### After a practitioner/CISO/design partner conversation:
1. Paste transcript - debrief auto-runs (template + 12 lenses + routing)
2. Design Partner Conversion auto-runs: maps their pain to current capabilities, identifies gaps, drafts copy-paste message to convert them to a trial
3. Founder sends the message (copy-paste from output)
4. Follow-up Action auto-created in Notion (5 days out)

### Preparing for a CISO meeting:
1. `/q-begin` — load current state
2. `/q-create talk-track CISO` — generate tailored talk track
3. `/q-draft talking-points [CISO name]` — person-specific prep

### Weekly planning:
1. `/q-begin` — load current state
2. `/q-plan` — review relationships and prioritize actions
3. `/q-create email [target]` — draft outreach for top priority

### LinkedIn engagement:

**Proactive mode (`/q-engage`):**
1. Pull Contacts DB for Type = VC, Design Partner, CISO, Advisor, Connector with Status = Active or Warm or Design Partner Status = Prospect
2. For each target: Use Chrome browser to navigate to each target's LinkedIn profile and read their recent posts (last 7 days). Process sequentially (one browser tab).
3. Cross-reference with Notion LinkedIn Tracker (last comment date - enforce 1 comment/person/week rule)
4. Filter to contacts who posted in last 48h AND haven't been engaged in 7+ days
5. For each post: evaluate for **market intelligence** first (six lenses: problem language, category signal, objection preview, competitive intel, buyer process, narrative check). If the post has canonical value, log to `canonical/market-intelligence.md` before generating engagement copy. This applies to ALL posts read, not just ones we comment on.
6. Generate 1 copy-paste ready comment per target (2-3 sentences, pool-appropriate style)
7. Output COPY-PASTE READY hitlist:
   ```
   ENGAGEMENT HITLIST (today) - [X] engagements, ~[X] min total

   1. [Name] - [Role] at [Company] ([pool])
      Post: "[first 120 chars of their post]..."
      Link: [LinkedIn post URL]
      Comment (copy-paste):
      "[ready-to-post comment, 2-3 sentences]"
      Energy: Quick Win | Time: 3 min

   2. [Name] - [Role] at [Company] ([pool])
      Post: "[first 120 chars of their post]..."
      Link: [LinkedIn post URL]
      Comment (copy-paste):
      "[ready-to-post comment, 2-3 sentences]"
      Energy: Quick Win | Time: 3 min
   ```
8. Cap at 5 engagements per hitlist (ADHD-friendly, no overwhelm)
9. After founder confirms which comments they posted, log each to Notion LinkedIn Tracker

**Design Partner outreach mode (`/q-engage dp-outreach`):**

For prospects with DP Status = Prospect who have NOT been contacted yet:
1. **Research** (via Chrome): Navigate to each prospect's LinkedIn profile via Chrome browser. Read their profile data AND recent posts/activity. Extract:
   - What they post/comment about (topics, themes, pain points)
   - Specific recent posts (quotes, subjects)
   - Professional focus areas and what they care about
   - Any angles connecting to {{YOUR_PRODUCT}}'s positioning
2. **Personalize** using the `cold-email` marketing skill and `marketing/templates/cold-outreach.md` template: For each prospect, craft:
   - Touch 1 comment (if they have recent posts to comment on)
   - Connection request (under 300 chars) referencing something specific from their activity
   - Follow-up DM (under 500 chars) referencing their specific work, asking a genuine question, with UTM-tagged demo link as async CTA (e.g., `demo.{{YOUR_DOMAIN}}?utm_source=linkedin&utm_medium=dm&utm_campaign=cold-outreach&utm_content=[prospect-slug]`)
3. **Save** all messages to `output/design-partner/personalized-outreach-YYYY-MM-DD.md`
4. **Update Notion** contacts with research findings (What They Care About, Follow-up Action, Strategic Value)
5. **Output** execution sequence (who to contact first, Touch 1 vs Touch 2)

**Rules for DP outreach personalization (MANDATORY):**
- Every message MUST reference something specific the person wrote, shared, spoke about, or cares about
- Generic templates with only name/company swapped are NOT acceptable
- Use Chrome browser for all LinkedIn research. Navigate to each prospect's profile to read their activity and posts.
- The `cold-email` marketing skill must be invoked for message generation
- Playbook details in `output/design-partner/cold-prospecting-playbook.md`

**Reactive mode (ad-hoc screenshot):**
When founder shares a LinkedIn post screenshot at any time (no command needed):
1. **Identify** — Extract person name, role, company from screenshot
2. **Categorize** — Determine pool: VC | Design Partner | CISO | Angel | Advisor | Connector | Practitioner
3. **Check Notion** — Search Contacts DB. If exists, pull history. If new, flag for creation.
4. **Market intelligence check** — Before generating a comment, evaluate the POST CONTENT for canonical value using the same 6 lenses (problem language, category signal, objection preview, competitive intel, buyer process, narrative check). If the post has canonical value, log to `canonical/market-intelligence.md`. This happens regardless of whether we comment.
5. **Generate 1 best comment** — The system picks the best style (Insight / Connector / Question) based on pool, context, and post content. No options to choose from, no decision paralysis. If the founder wants alternatives, they can ask. Grounded in:
   - The post's actual content
   - {{YOUR_PRODUCT}}'s canonical positioning
   - Person's pool and what matters to them
   - Prior interaction history (if any)
6. **Log to Notion** (after founder picks a comment):
   - If NEW person: Create Contact (Name, Role, Company, Type=pool, Status=Warm) + LinkedIn Tracker entry (Type=Comment, post summary, comment posted, Date=today)
   - If EXISTING person: Create LinkedIn Tracker entry linked to Contact, update Last Contact date
   - Set Follow-up Date: 5-7 days out on LinkedIn Tracker entry

**Rules (from `canonical/engagement-playbook.md`):**
- Never pitch {{YOUR_PRODUCT}} in comments unless directly asked
- Max 3-4 sentences per comment
- One comment per person per week (unless they reply)
- Every engagement logged to Notion — no exceptions
- Comment style adapted to pool (VCs get domain insight, practitioners get peer validation)

### Process Improvement Auto-Post (TRIGGERED AUTOMATICALLY)

**Trigger:** Whenever Claude makes a process improvement during ANY session (new morning routine step, new automation, new Notion integration, new workflow, new command, system upgrade), Claude MUST auto-draft a LinkedIn + X post about it before the session ends.

**What counts as a process improvement:**
- New step added to morning routine
- New automation or workflow built
- New Notion DB, field, or integration
- New command added to commands.md
- Relationship engine or engagement system upgrade
- Any change that makes the founder's daily operations more efficient

**Auto-draft format:**

LinkedIn post (save to `output/marketing/linkedin/linkedin-process-improvement-YYYY-MM-DD.md`):
- Hook: What changed and why it matters (1 sentence, pattern-interrupt)
- Context: The problem this solves for a solo/small-team founder (2-3 sentences)
- What I built: Specific description of the automation, no jargon (3-4 sentences)
- Result: What my day looks like now vs before (1-2 sentences)
- Angle: AI-native founder building in public. "This is what building a startup looks like when your co-founder is an AI."
- Tone: Honest, specific, vulnerable. Not "I'm so productive" - more "I have ADHD and this is how I cope with running a startup."
- NO {{YOUR_PRODUCT}} pitch. This is about the founder journey, not the product.
- End with a question to drive comments (e.g., "What's the most tedious part of your workflow that you wish was automated?")

X post (save to same file):
- 1-2 sentences, punchier version of the LinkedIn hook
- "Just automated [thing]. My morning routine now does [result] while I drink coffee."
- Link to LinkedIn post if it's a good one

**Voice rules for process improvement posts:**
- First person, casual, specific numbers when possible
- Show the before/after ("I used to spend 45 min finding posts to comment on. Now it's copy-paste.")
- ADHD angle is a strength, not a weakness ("My brain can't track 50 follow-ups. So I built a system that does.")
- Reference AI as a tool, not magic ("Claude generates the comments. I decide which ones sound like me.")

**After drafting:** Add to Daily Posts page in Notion as a to-do item. Tag as "Process Improvement" in the draft file.

### Relationship Progression Engine (no scheduled runner)

The ladder below is the stage model. The morning pipeline that ran it on a schedule (the daily hitlist, auto-advance, timeout checks, value-drop generation) is retired by `canonical/decisions.md` RULE-2026-08-30-A, and no job replaced it. A stage moves only when the founder reports what happened (e.g., "commented on Chris Long's post", "Paul accepted my request", "Aaron replied") and a session applies the Notion updates below.

**Relationship ladder (each stage auto-advances to the next):**

```
STAGE 1: WARM UP (DP Status: Prospect)
  Actions: Comment on 2-3 of their posts over 1-2 weeks
  System generates: copy-paste comments in daily hitlist
  Advance trigger: Founder says "commented on [name]'s post" x2-3
  Auto-updates: LinkedIn Tracker (Type: Comment), Contact Last Contact date

STAGE 2: CONNECT (DP Status: Prospect)
  Actions: Send connection request (copy-paste from hitlist)
  System generates: personalized connection request referencing their content
  Advance trigger: Founder says "[name] accepted my request"
  Auto-updates: LinkedIn Tracker (Type: Connection Request, Status: Responded), Contact Last Contact date
  Auto-generates: Follow-up DM for Stage 3 (copy-paste ready, queued for next day)

STAGE 3: FIRST DM (DP Status: Outreach Sent)
  Actions: Send value-first DM (copy-paste from hitlist, no pitch)
  System generates: DM asking a genuine question about their work/pain
  Advance trigger: Founder says "[name] replied to my DM"
  Auto-updates: LinkedIn Tracker (Type: Outreach DM, Status: Responded), DP Status to Outreach Sent, Contact Last Contact date
  Auto-generates: Reply DM for Stage 4

  Timeout: If no reply after 10 days, system generates a value-drop DM (share a relevant signal)
  Timeout 2: If no reply after 14 days total (2 touches), move to Cooling. System stops generating actions.

STAGE 4: CONVERSATION (DP Status: Outreach Sent)
  Actions: Continue DM conversation, aim toward a call
  System generates: reply suggestions based on what they said
  Advance trigger: Founder says "scheduled a call with [name]" or "demo booked with [name]"
  Auto-updates: Contact Status to Active, creates Calendar prep action
  Auto-generates: Meeting prep brief (from their profile + posts + what they care about)

STAGE 5: DEMO/CALL (DP Status: Demo Done)
  Actions: Run the call, then debrief
  System generates: meeting prep in morning briefing, debrief prompt after
  Advance trigger: Founder runs /q-debrief
  Auto-updates: DP Status to Demo Done, creates Interaction in Notion, generates follow-up email
```

**Founder reporting protocol (what to say after doing things):**

The founder can report in natural language. The system parses and auto-updates everything.
Nothing auto-detects these. The morning pipeline's calendar and LinkedIn scans that did are retired (RULE-2026-08-30-A), so every row below is reported.

| What founder says | System does | Auto-detected? |
|---|---|---|
| "commented on [name]'s post" | Log LinkedIn Tracker (Comment), update Last Contact | NO - must report |
| "sent connection request to [name]" | Log LinkedIn Tracker (Connection Request) | NO - must report |
| "sent DM to [name]" | Log LinkedIn Tracker (Outreach DM) | NO - must report |
| "scheduled call with [name]" | Update Status to Active, create Meeting Prep | NO - must report |
| "[name] accepted" | Update LinkedIn Tracker, generate Stage 3 DM | NO - must report |
| "[name] replied" | Update LinkedIn Tracker, generate reply | NO - must report |
| "[name] went cold" or "skip [name]" | Move to Cooling/Cold/Passed, remove from hitlist | NO - must report |

**What the founder NEVER needs to do:**
- Run /q-wrap then /q-handoff separately (auto-chained)

The daily RELATIONSHIP ACTIONS hitlist (follow-ups due, connection and DM timeouts, stage readiness) was generated by the morning pipeline's engagement step, retired by RULE-2026-08-30-A. Nothing generates it now.

**Notion updates (all automatic, founder does nothing):**

When founder reports an action, the system immediately:
1. Creates LinkedIn Tracker entry (Title, Type, Status, Date, Content Summary, Target Contact relation, Follow-up Date)
2. Updates Contact's Last Contact date
3. Updates Contact's Follow-up Action to the next step
4. Updates Contact's Design Partner Status if stage changed
5. Updates Contact's Status if needed (e.g., Warm -> Active)
6. Creates next Action in Actions DB (Energy: Quick Win, Time Est: 3 min or 5 min)

### Notion sync (weekly or after batch updates):
1. `/q-sync-notion` — push local changes to Notion, pull Notion changes to local
   - **Local → Notion:** New debriefs → Interactions, updated contacts → Contact properties, pipeline changes → Investor Pipeline
   - **Notion → Local:** Follow-up dates changed in Notion → relationships.md, pipeline stage changes → current-state.md
   - **Notion IDs:** See `my-project/progress.md` entry "2026-02-27 — Notion Founder CRM Built" for all database data_source_ids

### Morning briefing (`/q-morning`):

> **`/q-morning` is the one-message day brief:** `python3 q-system/.q-system/scripts/morning-brief.py`.
> Its sections are `SECTIONS` and `OPTIONAL_SECTIONS` in that file. A section it could not read says COULD NOT READ, never "nothing".

The 9-phase agent pipeline it replaced (the orchestrator, its agent prompts and bus files) is RETIRED by `canonical/decisions.md` RULE-2026-08-30-A. Do not run it. Root `CLAUDE.md` describes the brief's sections and its retired launchd jobs.


### Content intelligence (`/q-content-intel`):

> Scrape your own content across all platforms. Analyze what works vs. what doesn't. Build a data-driven content scoring model.

**Full run (weekly, or on demand):**

1. **Scrape all platforms** using Chrome (LinkedIn), the canonical Reddit tooling (reddit-build-radar), Apify (X only), and RSS feeds (Medium, Substack):
   - **LinkedIn:** Navigate to founder's profile via Chrome. Pull last 30 days of posts. Extract: text, impressions, likes, comments, reposts, date/time posted.
   - **X/Twitter:** Apify `apidojo~tweet-scraper` on {{YOUR_X_HANDLE}}. Pull last 30 days. Extract: text, impressions, likes, retweets, replies, quotes, date/time.
   - **Medium:** Pass 1: `WebFetch(url="https://medium.com/feed/@{{YOUR_MEDIUM_HANDLE}}", prompt="Extract all articles: title, URL, author, date, content text. Numbered list.")`. Pass 2: Navigate to each article via Chrome for claps, responses, read ratio (RSS has no engagement metrics).
   - **Reddit:** Use the canonical Reddit tooling — the reddit-build-radar engine (`projects/reddit-build-radar/`, arctic-shift mirror with a pullpush fallback) — via Bash/scripts (a script/ingestion path, NOT an MCP) to pull the user's posts (`{{YOUR_REDDIT_USERNAME}}`, ~20). Returns posts with title, score, comments, subreddit, full content. Pull last 30 days.
   - **Substack:** `WebFetch(url="https://{{YOUR_SUBSTACK}}.substack.com/feed", prompt="Extract all posts: title, URL, date, content text. Numbered list.")`. Open rate requires Substack dashboard via Chrome.

2. **Normalize and rank:**
   - Calculate engagement rate per post: (likes + comments + reposts) / impressions
   - Rank all posts by engagement rate across each platform
   - Tag each post with its content theme (1-8 from `marketing/content-themes.md`)
   - Tag each post with format: signals, thought leadership, hot take, BTS, thread, article, comment

3. **Pattern extraction:**
   - **Top 20% posts:** What language, format, topic, length, time-of-day do they share?
   - **Bottom 20% posts:** What patterns do they share? What to avoid?
   - **Theme analysis:** Which themes perform best on which platforms?
   - **Format analysis:** Which format (signals vs TL vs hot take vs thread) gets most engagement per platform?
   - **Timing analysis:** What day/time combinations produce highest engagement?
   - **Hook analysis:** Extract first lines of top performers. What makes them stop the scroll?
   - **Language analysis:** Extract specific phrases, framings, and words that appear in top performers but not bottom performers.

4. **Update `canonical/content-intelligence.md`:**
   - Refresh all Performance Baselines tables
   - Add/update entries in "What Works" and "What Doesn't Work"
   - Update Theme Performance table with actual data
   - Update Content Scoring Model criteria based on patterns found
   - Add Weekly Intel Log entry with raw observations

5. **Generate recommendations:**
   ```
   CONTENT INTELLIGENCE REPORT

   DATA PULLED:
   LinkedIn: [X] posts scraped
   X: [X] tweets scraped
   Medium: [X] articles scraped
   Reddit: [X] posts scraped
   Substack: [X] newsletters scraped

   TOP PERFORMERS (by engagement rate):
   1. [platform] - [post summary] - [rate]
   2. [platform] - [post summary] - [rate]
   3. [platform] - [post summary] - [rate]

   BOTTOM PERFORMERS:
   1. [platform] - [post summary] - [rate]
   2. [platform] - [post summary] - [rate]
   3. [platform] - [post summary] - [rate]

   PATTERNS FOUND:
   - Works: [specific pattern with evidence]
   - Works: [specific pattern with evidence]
   - Doesn't work: [specific pattern with evidence]

   LANGUAGE:
   - Reuse: "[exact phrase]" (appeared in X top posts)
   - Avoid: "[exact phrase]" (appeared in X bottom posts)

   THEME RANKING (best to worst):
   [ordered list with engagement rates]

   RECOMMENDATIONS FOR NEXT WEEK:
   1. [specific, actionable change]
   2. [specific, actionable change]
   3. [specific, actionable change]
   ```

6. **Save report** to `output/content-intel/content-intel-YYYY-MM-DD.md`

**Quick score (on demand, for any draft):**

Run `/q-content-intel score` with a draft post. Scores it 1-5 on hook strength, pattern match, platform fit, timing, and novelty using current `canonical/content-intelligence.md` data. Returns pass/revise/rethink recommendation.

**Cost estimate:** Apify ~$0.50 per run (X/Twitter only). The canonical Reddit tooling (reddit-build-radar), RSS feeds, and Chrome are free (included in Claude Max plan).

---

### Investor update (`/q-investor-update`):

> Milestone-triggered investor update email. Drafts a concise, high-signal update for the full VC list. Not a newsletter - a founder update that makes VCs feel like insiders.

**When to run:** On demand after a milestone. (The morning pipeline flag that once prompted it is retired, RULE-2026-08-30-A.)

**Workflow:**

1. **Pull current state:**
   - Read Investor Pipeline DB (DB fd92016f-7890-40c3-abe9-154c864e05b3) for all VCs with status != Passed
   - Read `my-project/relationships.md` for anyone tagged "quarterly update list"
   - Read `my-project/progress.md` for recent milestones since last update
   - Read `memory/morning-state.md` -> "Investor Update Tracker" for last update date and content

2. **Identify what's new since last update:**
   - New design partners or LOIs
   - Product milestones (features shipped, demo improvements, code metrics)
   - New thesis endorsers or CISO validations
   - Notable conversations (only share if the person would be comfortable being named)
   - Content/community traction (if meaningful - LinkedIn engagement, Medium reads, speaking invites)
   - Team updates (hires, advisors)
   - Upcoming events (RSA, conferences, pitch competitions)

3. **Draft the update email:**
   - **Template:** Read `marketing/templates/investor-update.md` for structure and rules.
   - **Format:** Plain text email. No HTML, no fancy formatting. Founder-to-investor voice.
   - **Structure:**
     ```
     Subject: {{YOUR_PRODUCT}} Update - [Month] [Year] - [1 headline]

     Hi [first name],

     Quick update on {{YOUR_PRODUCT}} since we last talked.

     HIGHLIGHT (1 sentence - the single biggest thing)
     [The one thing that moves the needle most]

     PRODUCT
     - [2-3 bullets, concrete, no fluff]

     TRACTION
     - [Design partners, conversations, pipeline numbers]

     WHAT'S NEXT
     - [2-3 bullets on immediate priorities]

     ASK (optional - only if there's a specific, low-effort ask)
     - [Intro to a specific person, feedback on a specific thing]

     Thanks for following along.
     Assaf
     ```
   - **Rules:**
     - Under 300 words. VCs scan, they don't read.
     - Lead with the strongest proof point, not vision.
     - No "we're excited to announce" or "thrilled to share" - just state the fact.
     - Numbers over adjectives. "3 design partners" not "growing traction."
     - The ASK must be specific and low-effort. "Would you intro me to [Name] at [Company]?" not "Let me know if you know anyone."
     - Personalize the ASK per VC based on their portfolio/network (batch of 3-4 variants max).

4. **Generate variants:**
   - **Active pipeline VCs** (status: Follow-up, First Meeting): Include ASK tailored to their portfolio.
   - **Thesis nod VCs** (status: First Meeting done, no next step): Standard update, no ASK. Let the traction speak.
   - **Warm connectors** (people who offered intros): Include specific intro ASK if relevant.
   - **BCC list** (everyone else on the update list): Standard update, generic sign-off.

5. **Save and track:**
   - Save draft to `output/investor-updates/investor-update-YYYY-MM-DD.md`
   - Include the recipient list with variant assignments
   - Update `memory/morning-state.md` -> "Investor Update Tracker" with date and summary
   - Create Action: "Review and send investor update" (Energy: Deep Focus, Time: 15 min, Priority: Today)

6. **Output:**
   ```
   INVESTOR UPDATE DRAFT

   Recipients: [X] active pipeline + [Y] thesis nod + [Z] connectors = [total]

   STANDARD VERSION:
   [full email text]

   VARIANT A (active pipeline - [names]):
   [ASK paragraph customized]

   VARIANT B (connectors - [names]):
   [ASK paragraph customized]

   Saved to: output/investor-updates/investor-update-YYYY-MM-DD.md
   ```

**Post-send tracking:**
After founder confirms the update was sent, update:
- `memory/morning-state.md` -> "Investor Update Tracker" -> Last sent date
- Notion Interactions DB: Create one entry "Investor Update - [Month] [Year]" (Type: Email, Source: Q Debrief)
- Any VC who replies: create individual Interaction entries and update relationship status

---

### Marketing commands (`/q-market-*`):

**`/q-market-plan` — Weekly content planning (run Monday or start of week):**

1. Read `marketing/editorial-calendar.md` for this week's theme assignments
2. Read `marketing/content-themes.md` for theme details and canonical sources
3. Check `memory/marketing-state.md` for last week's publish log (what landed, what was skipped)
4. Check recent debriefs in `my-project/progress.md` for fresh insights that map to themes
5. **Read `canonical/market-intelligence.md`** for recent market signals. Use buyer language from the Problem Language section when writing about matching themes. Prioritize topics that align with Category Signals or market patterns detected in the last 2 weeks. If the market is talking about something we have a theme for, that topic gets priority this week.
6. Assign specific topics to each content slot:
   - Tue LinkedIn TL: [theme] + [specific angle based on recent signals, debriefs, or calendar]
   - Thu LinkedIn TL: [theme] + [specific angle]
   - Fri Medium: [theme] + [specific deep dive topic]
   - Sun Substack: [theme] + [newsletter angle - can repurpose/expand Medium article or be original]
6. Check for upcoming meetings (from Calendar) — auto-queue one-pagers and meeting decks
7. Update `marketing/editorial-calendar.md` with assigned topics
8. Create Notion Editorial Calendar DB entries for each planned piece
9. Create Notion Content Pipeline DB entries (Status: Idea) for each
10. Output weekly plan:
    ```
    📅 CONTENT PLAN (week of [date])
    Cycle week: [1-4]

    Tue: [Theme] — [Topic] (LinkedIn TL + carousel)
    Thu: [Theme] — [Topic] (LinkedIn TL + carousel)
    Fri: [Theme] — [Topic] (Medium draft + header image)
    Sat: Substack newsletter draft (can repurpose/expand Medium or be original)
    Sun: Medium publish + Substack publish

    Daily: Signals posts (LinkedIn + X) with social card visuals

    Meeting prep:
    - [Name] — one-pager queued
    - [Name] — custom deck queued (Gamma)

    Stale assets to refresh: [list or "None"]
    ```

**`/q-market-create [type] [topic]` — Content generation:**

Supported types and their templates:

| Type | Template | NotebookLM | Gamma Visual | Output Dir |
|------|----------|-----------|-------------|-----------|
| `linkedin` | linkedin-thought-leadership.md | If theme benefits | Yes (social card or carousel) | output/marketing/linkedin/ |
| `x` | x-thought-leadership.md | If theme benefits | Yes (social card) | output/marketing/x/ |
| `medium` | medium-article.md | Yes (primary) | Yes (header image + social card) | output/marketing/medium/ |
| `substack` | substack-newsletter.md | Yes (primary) | Yes (newsletter header) | output/marketing/substack/ |
| `one-pager` | one-pager.md | Yes (industry context) | Yes (document format) | output/marketing/one-pagers/ |
| `outreach` | outreach-email.md | No | No | output/marketing/outreach/ |
| `deck` | slide-deck-brief.md | Optional | Yes (presentation format) | output/marketing/decks/ |
| `follow-up` | follow-up-email.md | No | No | output/marketing/outreach/ |
| `reddit` | reddit-post.md | No | No | output/marketing/reddit/ |
| `investor-update` | investor-update.md | No | No | output/investor-updates/ |

Workflow for each type:
1. Read the corresponding template from `marketing/templates/`
2. **Read `canonical/content-intelligence.md`** for current performance patterns. Use high-performing language, formats, and hooks. Avoid low-performing patterns. This step is MANDATORY for linkedin, x, and medium types.
2.1. **Read `canonical/market-intelligence.md`** for buyer language and market signals. When writing about a topic, use the verbatim problem language from practitioners instead of our marketing copy where possible. If the market-intelligence file has relevant category signals or objection previews, address them in the content. This step is MANDATORY for linkedin, x, medium, and outreach types.
2.5. **Read `marketing/brand-kit.html`** for visual identity (colors, fonts, components, layout patterns). This step is MANDATORY for one-pager, deck, and any HTML/visual output. For linkedin, x, and medium types, reference the brand kit when generating any accompanying visual assets (social cards, carousels, banners). Use the CSS variables (--k- prefix), type scale, component patterns, and CNS color naming from the kit.
3. Follow template's pre-generation steps (canonical sources, NotebookLM queries, CRM lookup)
4. Generate content following template structure, informed by content intelligence patterns
5. **Generate Gamma visual (MANDATORY for all content types except outreach/follow-up/reddit/investor-update):**
   - **linkedin:** Call `mcp__gamma__generate_gamma` with format "social", inputText = post summary + key stat/quote. For thought leadership, generate a carousel (format "presentation", 3-5 slides, one insight per slide). Save Gamma URL + export links alongside the post file.
   - **x:** Call `mcp__gamma__generate_gamma` with format "social", inputText = hot take or key stat. Single image card. Save URL + exports.
   - **medium:** Call `mcp__gamma__generate_gamma` twice: (1) format "social" for article header image (title + key visual), (2) format "social" for LinkedIn/X sharing card. Save both URLs.
   - **substack:** Call `mcp__gamma__generate_gamma` with format "social", inputText = newsletter title + key insight. Newsletter header image. Save URL + exports.
   - **deck:** Call `mcp__gamma__generate_gamma` with format "presentation" and inputText built from `slide-deck-brief.md`. Then `mcp__gamma__get_gamma_generation` for URL + exports.
   - **one-pager:** Call `mcp__gamma__generate_gamma` with format "document" and inputText built from `one-pager.md`. Then `mcp__gamma__get_gamma_generation`.
   - **Gamma visual prompt rules:** Always reference `marketing/brand-kit.html` colors and style in the prompt. Include "Use dark background (#0a0a12), indigo accent (#6366f1), green for data (#34d399). Instrument Serif for headlines, DM Sans for body." Keep text minimal on visuals. Stats and quotes are the anchors.
6. Run `marketing/content-guardrails.md` checks automatically
9. **Score against content intelligence** (for linkedin, x, medium): Run the Content Scoring Model from `canonical/content-intelligence.md`. Include score in output. If score < 3, flag for revision with specific suggestions based on what works.
10. Save to appropriate output directory
11. Create Content Pipeline DB entry (Status: Drafted)
12. Output: draft text + guardrail result + content intelligence score + file path (+ Gamma URL/exports if applicable)

**`/q-market-review [file]` — Content validation:**

1. Read the content file
2. Run ALL checks from `marketing/content-guardrails.md`:
   - Misclassification check
   - Language check (banned words, emdashes)
   - Overclaiming check (all 14 RULEs)
   - Decision compliance check
   - Voice check (channel-appropriate)
   - Channel-specific checks
3. Output PASS/FAIL with specific issues and fix suggestions
4. If PASS: Update Content Pipeline DB entry to Status: Reviewed, Guardrails Passed: Yes

**`/q-market-publish [file]` — Mark content published:**

1. Read the content file
2. Verify guardrails have passed (check Content Pipeline DB or re-run if needed)
3. Update Content Pipeline DB: Status → Published, Published Date → today
4. Update Editorial Calendar DB if applicable: Status → Published
5. Update `memory/marketing-state.md`:
   - Add to Publish Log
   - Update Content Cadence for current week
   - Increment Pipeline Summary counts
6. Output confirmation with publish details

**`/q-market-assets` — Asset refresh:**

1. Read `memory/marketing-state.md` Asset Freshness table
2. For each asset, check source file modification dates:
   - Read each source file's content and compare against asset content
   - If source has material changes since last refresh → mark stale
3. For stale assets: regenerate from current canonical sources
4. Check Gamma Deck Tracker: compare canonical file dates against deck generation dates
   - If positioning changes since deck generation → flag deck for re-generation
   - Optionally: generate new Gamma deck via `mcp__gamma__generate_gamma`
5. Update `memory/marketing-state.md` with new refresh dates
6. Update Asset Library DB in Notion
7. Output:
   ```
   ASSET REFRESH REPORT

   REFRESHED:
   - [asset name] — source changed: [what changed]

   CURRENT (no changes needed):
   - [asset name]

   GAMMA DECKS:
   - [deck name] — [Current / Needs Review / Re-generated]

   All assets: [X current / Y refreshed / Z flagged]
   ```

**`/q-market-status` — Marketing snapshot:**

1. Read `memory/marketing-state.md`
2. Pull Content Pipeline DB counts from Notion
3. Output:
   ```
   📣 MARKETING STATUS

   PIPELINE:
   Ideas: [X] | Drafted: [X] | Reviewed: [X] | Published: [X] | Killed: [X]

   THIS WEEK'S CADENCE:
   Signals: [X/5] | TL Posts: [X/2] | Medium: [status]

   ASSET HEALTH:
   [X/5] current | [list stale if any]

   GAMMA DECKS:
   [deck name] — [status] — [url]

   RECENT PUBLISHES:
   [last 5 from publish log]

   STALE DRAFTS:
   [list or "None"]
   ```

---

### Marketing system cross-references:

**Files:**
- System overview: `marketing/README.md`
- Voice rules: `marketing/brand-voice.md`
- Theme rotation: `marketing/content-themes.md`
- Editorial calendar: `marketing/editorial-calendar.md`
- Guardrails: `marketing/content-guardrails.md`
- Templates: `marketing/templates/*.md`
- Assets: `marketing/assets/*.md`
- State: `memory/marketing-state.md`

**Notion databases:**
- Content Pipeline DB: (created by /q-market-plan first run)
- Editorial Calendar DB: (created by /q-market-plan first run)
- Asset Library DB: (created by /q-market-assets first run)
- Parent page: 314bf98c-0529-81bb-a576-d5982475fd2d (CRM parent)

**NotebookLM:**
- Marketing Knowledge Base notebook: bb6ae0cb-0677-4611-84ab-dde086461668

**Gamma MCP:**
- `mcp__gamma__generate_gamma` — generate presentations, documents, social cards
- `mcp__gamma__get_gamma_generation` — retrieve URLs and export links
- Existing deck: https://gamma.app/docs/sqm26tt7e54f8kj (Short Deck v3)
- Edit queue: saved to `output/` on first use

---

### `/q-checkpoint` — Auto-save canonical state:

> Runs automatically inside `/q-end`. Can also be invoked manually at any time.

1. **Snapshot canonical file state:**
   - List all canonical files (`canonical/*.md`, `my-project/*.md`, `CLAUDE.md`) with their current line counts
   - Compare against last checkpoint entry in `my-project/progress.md` to identify what changed

2. **Verify consistency:**
   - Run decision compliance check: grep all active RULEs from `canonical/decisions.md` across canonical files
   - Flag any violations (but do NOT block the checkpoint)

3. **Log to `my-project/progress.md`:**
   - Add a new entry with today's date, mode summary, and all canonical changes made this session
   - List files changed, key insights, and next steps

4. **Output:**
   ```
   CHECKPOINT SAVED
   Files changed this session: [list]
   Decision compliance: [PASS or violations]
   Logged to: my-project/progress.md
   Last checkpoint: [timestamp]
   ```

### `/q-end` — End session (auto-checkpoints first):

1. **Run `/q-checkpoint`** (Steps 1-3 above). This ensures state is always saved even if the founder forgets.

2. **Session summary:**
   - List all canonical files modified during this session
   - List all Notion records created/updated
   - List any new RULEs added to `decisions.md`
   - Note any unresolved items (flagged as {{UNVALIDATED}} or {{NEEDS_FOUNDER_INPUT}})

3. **Output:**
   ```
   SESSION COMPLETE

   CHANGES:
   - [file]: [what changed]
   - [file]: [what changed]

   NOTION UPDATES:
   - [X] contacts created/updated
   - [X] interactions logged
   - [X] actions created

   OPEN ITEMS:
   - [any unresolved markers or pending decisions]

   Checkpoint saved. You can close this session.
   ```

---

### Evening wrap (`/q-wrap`):

> 10-minute end-of-day system health check. Closes open loops, previews tomorrow.

Use the `/q-wrap` skill for the full workflow (5 steps).

**Quick summary:**
1. **Effort log** (2 min): Count actions taken today from Notion. Track effort, not outcomes.
2. **Unfinished actions triage** (3 min): What carries over? What's stale? No guilt.
3. **Debrief check** (1 min): Any meetings without debriefs?
4. **Canonical drift check** (2 min): Any insights not yet in canonical files?
5. **Tomorrow preview** (2 min): Calendar + prep status for tomorrow's meetings.

**Structural lint (Fridays only, automatic):**
If today is Friday:
1. Run `python3 q-system/.q-system/scripts/content-lint.py --json`
2. Exit 0: log "Content lint: clean"
3. Exit 1: surface warnings to founder with one-line summaries
4. Exit 2: surface errors as blockers

**Source archive pruning (1st of month only, automatic):**
If today is the 1st:
1. Delete `*.md` files in `q-system/sources/` older than 90 days (preserve `.gitkeep`)
2. Log count of deleted files

**After wrap (all automatic, founder does nothing):**
- Auto-checkpoint
- Promote working memory to weekly if still relevant (`memory/working/` -> `memory/weekly/`)
- Clean up stale working memory (>48h old files)
- **Auto-run `/q-handoff`** to generate session handoff note. The founder NEVER needs to run /q-handoff separately after /q-wrap. It's always chained automatically.

**Telegram push (if configured):**
After the wrap completes, send the top 3 actions for tomorrow via Telegram MCP. Format:
```
Tomorrow's top 3:
1. [action] (Quick Win, 5 min)
2. [action] (Quick Win, 10 min)
3. [action] (Deep Focus, 30 min)
```
This gives the founder a preview on their phone so they wake up knowing what's first.

---

### Session handoff (`/q-handoff`):

> Formal session-end message for the next session. Ensures continuity across context window resets.

Use the `/q-handoff` skill for the full spec.

**When to trigger:**
- User says "done", "stopping", "wrapping up"
- Context window >80% consumed
- After `/q-wrap` completes
- Before expected context compaction

**Saves to:** `memory/last-handoff.md` (overwritten each time)

**The next session reads this through the SessionStart hook `q-system/hooks/session-start.py`** to pick up where the last session left off.

After a context compaction, the PostCompact hook `q-system/hooks/post-compact.sh` re-injects mode, loops and voice reminders. `/q-morning` is the one-message day brief and does not detect missed wraps, so run `/q-wrap` at end of day.
<!-- ASK-7042: this text was the 'Session Continuity' section of q-system/CLAUDE.md. Its every claim is done by a hook, so it is reference, not a rule; in a rule file any edit to it needs a Rule-ID and a wired enforcer (rule_gate.py, RULE-2026-11-08-CODE), and the ASK-1930 wording fix made every instance's Stop refuse. -->

---

### Reality check (`/q-reality-check`):

> Challenger mode. Stress-tests current positioning, claims, and assumptions against evidence.

**Purpose:** Prevent confirmation bias. The system normally optimizes for the founder's positioning. This command temporarily reverses that and argues AGAINST current assumptions.

**Workflow:**

1. **Read all canonical files** to understand current claims and positioning.

2. **Read `canonical/market-intelligence.md`** and cross-reference against positioning. Specifically check:
   - Does the Problem Language section describe the pain the way WE describe it? If not, are we using the wrong words?
   - Do Category Signals suggest the market wants what we're building, or something adjacent?
   - Do Objection Previews reveal concerns we haven't addressed in `canonical/objections.md`?
   - Does the Narrative Validation Log show a pattern of confirms or contradicts?
   - Are there Competitive Intel entries that change our differentiation story?

3. **Challenge each claim category:**

   **Positioning challenges:**
   - "You say {{YOUR_PRODUCT}} is {{YOUR_METAPHOR}}. What if enterprises already have this and you're solving a problem that doesn't exist at your target scale?"
   - "You say detection is one of seven artifact types. Can you name a customer who cares about artifact type #5 (email transport rules)?"
   - "What if the 'governance wedge' only matters to compliance-heavy industries and the broader market doesn't care?"

   **Traction challenges:**
   - "You have X design partners. How many have actually used the product vs. just said 'interesting'?"
   - "Your outreach reply rate is X%. Is that because of personalization or because you're contacting the wrong people?"
   - "What's the fastest path to $100K ARR and does your current pipeline support it?"

   **Market challenges:**
   - "Name 3 companies that tried to build this category and failed. Why did they fail? Why won't you?"
   - "If this problem is real, why hasn't Splunk/Palo Alto/CrowdStrike built it?"
   - "What happens to your value prop when LLMs get 10x cheaper and every tool can 'learn'?"

3. **For each challenge:**
   - State the challenge clearly
   - Rate current evidence: STRONG (data backs it), MODERATE (anecdotal), WEAK (assumption only)
   - If WEAK: flag for validation with a specific experiment
   - If MODERATE: suggest how to strengthen to STRONG

4. **Output:**
   ```
   REALITY CHECK - [date]

   STRONG (backed by evidence):
   - [claim] - evidence: [specific data point]

   MODERATE (anecdotal, needs strengthening):
   - [claim] - evidence: [what we have] - to strengthen: [what to do]

   WEAK (assumption, needs validation):
   - [claim] - experiment: [specific test to run]

   BLIND SPOTS:
   - [things we haven't considered or tested]

   HARDEST QUESTION A VC WILL ASK:
   "[the one question we can't answer yet]"
   ```

5. **Rules:**
   - This is NOT hostile. It's Socratic. The goal is to find weak spots before a VC does.
   - No ADHD-unfriendly delivery. Present challenges as puzzles to solve, not failures to fix.
   - Each weak claim gets paired with a concrete, small experiment to validate it.
   - Run monthly or before major VC meetings.

---

### Prediction tracking and outreach A/B testing: RETIRED

Both ran inside the morning pipeline: predictions and style codes were written at outreach generation and matched to outcomes during the DM check and scoring steps. That pipeline is retired by `canonical/decisions.md` RULE-2026-08-30-A, and `memory/working/predictions.jsonl` never held a row (0 bytes, measured 2026-12-12). No outreach prediction or style code is written or matched now. The predict-first debrief step below is the file's only remaining writer (`debrief_prediction` rows).

---

### Predict-first prompting (in debriefs):

> Before processing a debrief, predict what the conversation surfaced. Then compare against reality.

**Added to `/q-debrief` workflow, between Steps 2 and 3:**

After reading the person's history (Step 2) but BEFORE the founder describes the conversation (Step 3):

1. **System predicts:**
   - "Based on [person]'s profile and our history, I predict this conversation surfaced:"
   - Top 3 likely objections (from objections.md)
   - Top 3 likely topics (from their LinkedIn + what they care about)
   - Likely relationship outcome (warmer/cooler/same)

2. **Founder describes the conversation.**

3. **System compares:**
   - "Predicted [objection X]. Actual: [what happened]."
   - Log accuracy to `memory/working/predictions.jsonl` (type: `debrief_prediction`)

4. **Value:** Forces the system to develop better models of each contact. Wrong predictions reveal gaps in the canonical files.

---

### Memory management:

> Time-stratified memory architecture. Working/weekly/monthly layers.

**Directory structure:**
```
memory/
├── working/          # Session-scoped, ephemeral (<48h)
├── weekly/           # 7-day rolling window
├── monthly/          # Persistent insights
├── last-handoff.md   # Session handoff note (from /q-handoff)
├── morning-state.md  # Morning routine state tracker
├── marketing-state.md # Marketing system state
└── graph.jsonl       # Entity-relationship knowledge graph
```

**Lifecycle:**
- `working/` files created during sessions. Cleaned (>48h old) or promoted to `weekly/` during `/q-wrap`.
- The weekly review of `weekly/` and the 1st-of-month review of `monthly/` ran inside the morning pipeline, retired by RULE-2026-08-30-A. No job reviews or promotes these layers now.

---

### Graph knowledge base:

> Structured entity-relationship triples for fast queries across contacts, companies, and concepts.

**File:** `memory/graph.jsonl`

**Format:** One JSON object per line:
```jsonl
{"s":"Edoardo Ermotti","p":"works_at","o":"14 Peaks Capital","t":"2026-03-12"}
{"s":"14 Peaks Capital","p":"invested_in","o":"Cybersecurity","t":"2026-03-12"}
{"s":"Henry Cashin","p":"introduced","o":"Edoardo Ermotti","t":"2026-03-12"}
{"s":"Scattered Spider","p":"exploits","o":"identity_gaps","t":"2026-03-11"}
```

**Triple types:**
- `works_at`, `role_is` - person-company-role
- `introduced`, `knows` - relationship edges
- `invested_in`, `portfolio_includes` - VC-company relationships
- `cares_about`, `posted_about` - interest mapping
- `objected_to`, `resonated_with` - conversation insights
- `exploits`, `targets` - threat intelligence linkage

**Who writes it:** the Stop hook `q-system/.q-system/scripts/kb-graph-guard.py` keeps it fresh, and `/q-debrief` and `/q-calibrate` add triples.

**When to query:** meeting prep ("Who else at [company] have we talked to?"), warm intro matching ("Who knows [prospect]?"), and content work ("Which contacts care about [topic]?"). `knowledge-inject.py` is the read side.

**Query via grep:** `grep '"s":"14 Peaks"' memory/graph.jsonl` to find all triples about 14 Peaks.

---

### Inter-skill review gates:

> Before outputting any claim, verify it against canonical files.

**Rule (applies to every output, not a morning step):**

Before ANY output that makes a factual claim about {{YOUR_PRODUCT}}, the system MUST:

1. **Check the claim against canonical files:**
   - Capability claims -> `my-project/current-state.md`
   - Market claims -> `canonical/talk-tracks.md` + `my-project/competitive-landscape.md`
   - Proof points -> `marketing/assets/proof-points.md` + `marketing/assets/stats-sheet.md`

2. **If the claim is NOT in a canonical file:**
   - Mark with `{{UNVALIDATED}}` if it's plausible but unproven
   - Mark with `{{NEEDS_PROOF}}` if it's a specific number or metric
   - BLOCK the output if it contradicts a canonical file (e.g., claiming a feature exists when current-state.md says it doesn't)

3. **Applies to:**
   - Outreach messages
   - Talk tracks generated by `/q-create`
   - Meeting prep briefs
   - Investor update drafts (`/q-investor-update`)
   - Content drafts (`/q-market-create`)

**This is a safety net, not a bottleneck.** Most claims will pass instantly because they come from canonical files. The gate catches hallucinated claims or outdated information.

---

### Fail-fast mode: RETIRED

The pre-run connection check and its HALTED protocol belonged to the retired pipeline. `canonical/decisions.md` RULE-2026-08-30-A names this exact probe table as a cause of death: two probed tools were renamed and Chrome was CRITICAL with no fallback, so a headless run could never pass. `morning-brief.py` replaces it per section: a source it cannot read prints COULD NOT READ, never "nothing", and the other sections still render.

---

### Decision origin tagging:

> Every decision in decisions.md gets an origin tag showing who made it.

**Tags (ENFORCED on all new RULE entries):**
- `[USER-DIRECTED]` - founder explicitly made this decision
- `[CLAUDE-RECOMMENDED -> APPROVED]` - Claude suggested, founder approved
- `[CLAUDE-RECOMMENDED -> MODIFIED]` - Claude suggested, founder changed
- `[CLAUDE-RECOMMENDED -> REJECTED]` - Claude suggested, founder rejected
- `[SYSTEM-INFERRED]` - Claude made this autonomously based on existing rules

**Monthly audit:** the SessionStart hook `q-system/.q-system/scripts/sycophancy-monthly-check.py` runs `sycophancy-harness.py --standalone` on the first session of each month. It counts `[CLAUDE-RECOMMENDED -> APPROVED|MODIFIED|REJECTED]` tags in `canonical/decisions.md` and surfaces a high rubber-stamp ratio in the session.

All existing rules in decisions.md are retroactively tagged `[USER-DIRECTED]` since they came from founder directives.

### By-hand and out-of-tree tools (the wiring record for scripts with no hook)

> Why this list exists: the capability gate counts a script as wired when any wiring surface (a hook or settings entry, plist, lefthook step, workflow, script, or doc under `q-system/.q-system/`, `.claude/` or `plugins/`) names it. A script that only a person or an `automation/` job runs has no hook, so its line here is its record. This is the gate's own definition of wired, the same for every doc; nothing here is checked beyond that name match. (ASK-6627)

| Script | Who runs it | Command |
|--------|-------------|---------|
| `granola-voice-synthesize.py` | `automation/voice_refresh.py` `refresh()` step, run by hand (the voice-refresh plist only runs `--stale-check`, which never reaches it) | `python3 q-system/.q-system/scripts/granola-voice-synthesize.py <corpus_dir>` |
| `founder-judge-calibration.py` | by hand, when a calibration question is asked | `python3 q-system/.q-system/scripts/founder-judge-calibration.py --help` |
| `run_type_baseline.py` | by hand, before and after each part under ASK-6014 | `python3 q-system/.q-system/scripts/run_type_baseline.py --table` |
| `instance-fact-inventory.py` | by hand, in the skeleton data-containment flow (tests in `q-system/.q-system/tests/separation/`) | `python3 q-system/.q-system/scripts/instance-fact-inventory.py --help` |
| `verify-containment-export.py` | by hand, in the skeleton data-containment flow (tests in `q-system/.q-system/tests/separation/`) | `python3 q-system/.q-system/scripts/verify-containment-export.py --help` |
