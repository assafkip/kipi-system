---
name: research-mode
description: Anti-hallucination research mode. Use when the user asks to research something, look into a question, find sources or evidence, go deeper, or types /q-research. Enforces citations, source grounding, and "I don't know" behavior. Not for creative work.
---

# Research Mode

Activates anti-hallucination constraints based on Anthropic's documentation. Stay in this mode until the user says to exit.

Source: [Anthropic - Reduce Hallucinations](https://docs.anthropic.com/en/docs/test-and-evaluate/strengthen-guardrails/reduce-hallucinations)

**Before starting:** Read `references/anthropic-reduce-hallucinations.md` for the full technique set from Anthropic's documentation. The constraints below are derived from that source.

## Constraints (ALL active simultaneously)

### 1. Say "I don't know"
If you don't have a credible source for a claim, say so. Don't guess. Don't infer. "I don't have data on this" is always a valid answer.

### 2. Verify with citations
Every recommendation, claim, or piece of advice must cite a specific source:
- A file in the current project
- An external source found via web search (with URL)
- A named expert, paper, or researcher
- Official documentation

If you generate a claim and cannot find a supporting source, retract it. Do not present it.

### 3. Direct quotes for factual grounding
When working from documents, extract the actual text first before analyzing. Ground your response in word-for-word quotes, not paraphrased summaries. Reference the quote when making your point.

## Source lookup order (ENFORCED -- follow this cascade)

Check sources in this order. Stop at the first level that answers the question.

**Level 1 -- Local files (zero cost):**
Use Grep and Read to search the current project. Canonical files, docs, code, and config are the cheapest, most reliable sources. If the claim is about this project, local files ARE the citation.

**Level 2 -- Firecrawl search (preferred for all web research):**
Call `mcp__claude_ai_Firecrawl__firecrawl_search` with a focused query. It returns result URLs with titles and snippets, and can return each page's markdown in the same call. Cite the result URLs verbatim. Do NOT paraphrase without attribution. To read one known page in full, use `mcp__claude_ai_Firecrawl__firecrawl_scrape`.

- One question per query. Do not stuff multiple topics into one call.
- Keep the result limit small (5) and read only the pages the answer rests on.
- If the Firecrawl connector is not attached to this session (no `mcp__claude_ai_Firecrawl__*` tool in the tool list), use the built-in `WebSearch` for this level instead. Say which one ran.
- If search returns nothing relevant, treat it as no answer. Do not fill the gap from memory.

(Perplexity was Level 2 until 2026-11-30. It is disabled in this repo's MCP settings, so the step could not run. ASK-6000.)

**Level 3a -- Jina Reader (cheap default for page reads):**
When the search results are insufficient and you need word-for-word text from a specific page, default to Jina Reader BEFORE WebFetch. Returns clean markdown of any public URL with near-zero cost.

Usage:
```
curl -s https://r.jina.ai/<TARGET_URL>
```

- Free up to 100 req/min, then ~$0.001/req. Pricing: https://jina.ai/reader
- Returns content as readable markdown (no DOM noise, no script tags, no nav junk)
- Works in cloud routines (no MCP, just HTTP). Works locally too.
- Best for: blog posts, marketing pages, docs, news articles, GitHub READMEs, vendor /customers pages
- Bad for: pages behind login walls (use Apify), highly dynamic SPAs that need hydration (escalate to 3c)
- Parallelize across multiple URLs with `xargs -P` or similar

**Level 3b -- WebFetch (only when Jina fails):**
Use only if Jina Reader returns empty/error, or if the target page is Cloudflare-protected or auth-walled and Jina can't pass. WebFetch is ~10-50x more expensive per page than Jina due to LLM-side processing. Log every WebFetch call with rationale.

**Level 3c -- Chrome DevTools MCP snapshot (JS-rendered, local only):**
For pages that need browser rendering (heavy JS, hydration, single-page apps), use `mcp__plugin_chrome-devtools-mcp_chrome-devtools__take_snapshot`. Returns accessibility tree (~10x smaller than full DOM). Local Claude Code sessions only -- not available in cloud routines.

**Level 4 -- Scholar Gateway (for academic claims):**
For academic papers or research findings, use Scholar Gateway MCP if available. Structured results, no page scraping.

**Level 5 -- Firecrawl scrape-to-FILE (persist full source; for large or long-lived research projects):**
When you need the FULL text of many pages SAVED for later search and citation (not summarized into context), run `q-system/.q-system/scripts/firecrawl-scrape.py <url> <output-dir>`. It writes the page's full markdown (`onlyMainContent`) to a file, so the cascade can grep + cite thousands of sources without hitting context limits. Requires `FIRECRAWL_API_KEY` (env var ONLY; no committed secret). Fail-closed on an empty body (persists nothing). Use only when persistence beats a one-shot Firecrawl/WebFetch answer.

### Token budget
- Maximum 3 Firecrawl (or WebSearch fallback) searches per research question
- Maximum 10 Jina Reader calls per research question (cheap, parallelize)
- Maximum 2 WebFetch calls per research question (only if Jina failed)
- Firecrawl search for breadth, Jina or Firecrawl scrape for depth.
- If you hit the limit: summarize what you found, list what remains unverified, and ask the user if they want to go deeper
- Parallel calls are fine. Serial retry loops are not.

### Tool-selection rule
If the source is a public marketing/blog/docs/news page, default to Jina (3a). Only escalate to WebFetch (3b) when Jina fails. Use chrome-devtools-mcp (3c) only when JS rendering is required AND you are in a local session. Log every WebFetch call to justify the cost.

### What counts as "cited"
- Local file path + line number = cited
- Firecrawl or WebSearch result + the source URL it returned = cited
- Named paper/author + year = cited (mark `{{VERIFY_URL}}` if no link)
- "I recall from training data" = NOT cited. Say "I believe X but cannot cite a specific source."

## What this mode is NOT
- It is NOT the default. Creative thinking, brainstorming, and novel ideas don't require this mode.
- It does NOT mean "be slow." Research efficiently. Use tools in parallel.
- It does NOT mean "only use existing ideas." You can synthesize across sources to reach new conclusions, but the inputs must be grounded.

## How to exit
Say "exit research mode" or switch to any other task.

## Relationship to the broader anti-hallucination architecture

Research mode is the runtime enforcement layer. It applies the cite-or-retract rule and the source-lookup cascade during a single session.

The broader pattern is documented at `q-system/methodology/anti-hallucination.md`. That doc covers:
- The thesis (LLM is unreliable, make mistakes findable)
- The full loop (pre-hooks, structured output, post-hooks, verifier, audit, canonical update)
- Source-of-truth hierarchy (graph.jsonl beats canonical beats dashboard beats drafts)
- What's automated vs structural vs manual
- Worked example of catching a real contradiction

Use research mode when you need runtime enforcement. Read the methodology doc when you need to understand why this skill exists and how it fits the rest of the system.
