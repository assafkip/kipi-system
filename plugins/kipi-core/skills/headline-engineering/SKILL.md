---
name: headline-engineering
description: Platform-optimized headline and hook engineering for X (Twitter), Reddit, LinkedIn, Medium, Substack. Apply when writing or reviewing any title, tweet, thread opener, Reddit post title, or social hook intended for public publication. Triggers on "write a headline", "draft a tweet", "X thread", "Reddit post", "LinkedIn post", "Medium article", "make this hook stronger", "shorter title", "more clickable", "the title is too long", or any time a draft has a title that will be seen by people outside the company.
---

# Headline Engineering

This skill fires whenever someone is writing or reviewing copy that has to earn a click.

It does NOT replace [[assaf-voice]] — voice DNA still applies. This skill handles the part voice doesn't: WHERE the copy will live and HOW that platform's audience decides what to click.

## Text in his voice: call the writer lane, never draft it

Rule-ID: RULE-2026-11-18-WRITER-ENTRY
Enforced by: ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/tests/test_writer_lane_entry_points.py

Founder, 2026-11-16, verbatim: "If something is set to go through my voice in any way, it must go through the full voice loop."

- The writer lane lives in the consulting repo. Run it from there: `cd ~/projects/consulting/q-consult`. In any other instance there is no lane, and every text you write is HAND-WRITTEN (last bullet).
- A post, comment, reply, thread, Substack piece or host note on a channel the lane lists: `python3 -m pipeline.social idea --channel <linkedin|threads|reddit|host-note|listing|substack> [--reply] "<his idea>"`. A comment on someone's post is `--reply`. Show what it returns. Do not edit it and do not write a version of your own.
- An email in his voice: `python3 -m pipeline.draft_email --purpose "<why>" --client "<to>" --context-file <notes>`.
- The lane writes the text and records who wrote it. Text you type carries a `hand` receipt, and every exit refuses it (RULE-2026-11-16-V). If the lane refuses or fails, report its message. Do not write the text yourself to get past it.
- Where no lane exists (X, Medium, DMs, talk tracks, slide copy, reports, or any instance but consulting), a working draft for him to read is allowed. Label it HAND-WRITTEN. It does not leave until he runs `python3 -m pipeline.writer_provenance waive` for that one document, from the consulting repo.
- This section overrides any line in a voice skill that says a skill, rather than the lane, writes the text. The voice files a skill loads are the lane's reference and your check, not a licence to draft.

## Load order

1. **Always load** `references/platform-hooks.md` — the 6 viral patterns.
2. **For specific platforms** load `references/headline-templates.md` — proven shapes per platform with examples.
3. **For challenges or updates** load `references/research-receipts.md` — the source data behind every claim in this skill.

## The decision tree

Apply in order:

**Step 1 — Identify the platform.** Don't write a "headline" abstractly. Write for X, OR for Reddit, OR for LinkedIn, OR for Medium. The same idea gets phrased four different ways.

**Step 2 — Pick the pattern.** Six patterns earn clicks (full detail in `references/platform-hooks.md`):
- A. Absurd-concrete-object ("Real LLM on a Game Boy Color")
- B. Confession + reversal ("I'm done with X")
- C. PSA / "admits" exposé ("Anthropic admits X")
- D. Specific number + impossible feat ("64-year-old problem solved")
- E. Naive question ("Forgive my ignorance but how is X better than Y?")
- F. "I asked X to..." setup ("I asked ChatGPT to imagine itself in retirement")

**Step 3 — Run the pattern test.** Which of A-F is this? If you can't name one, it's a generic AI-style title. Rewrite.

## Banned within the title

- Em dashes (—)
- Hashtags (in the title itself; OK below the body)

## When to use this skill alongside [[assaf-voice]]

Always. Voice handles tone and sentence DNA. This skill handles the hook shape and length. Both fire for any published content.

For DM / email / internal note → voice skill only, skip this one. DMs and emails start with "I", never with the recipient's name.
For LinkedIn post / Medium article / X thread / Reddit post / Substack → both fire.

## Quality check before output

Before returning a title to the founder, verify:

1. Identifiable pattern from A-F
2. No em dashes
3. Passes [[assaf-voice]] voice checks (scar / contrast / specificity / theater)

If any check fails, rewrite before output. Never output 3+ candidates without a recommended pick named explicitly ("My call: #1").
