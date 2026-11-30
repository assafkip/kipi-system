---
description: The style half of the voice engine (bands, templated shapes, corpus echo) on written drafts
paths:
  - "**/articles/**/*.md"
  - "**/blog/**/*.md"
  - "**/posts/**/*.md"
  - "**/newsletter/**/*.md"
  - "**/launch/**/*.md"
  - "**/outreach/**/*.md"
  - "**/marketing/**/*.md"
  - "**/social/**/*.md"
  - "**/linkedin*.md"
  - "**/twitter*.md"
  - "**/x[-_]*.md"
  - "**/medium*.md"
  - "**/substack*.md"
  - "**/email[-_]*.md"
  - "**/dm[-_]*.md"
  - "**/reply[-_]*.md"
  - "**/post[-_]*.md"
  - "**/draft[-_]*.md"
  - "**/*[-_]post[-_]*.md"
  - "**/*[-_]draft[-_]*.md"
  - "**/*[-_]reply[-_]*.md"
  - "**/*[-_]post[-_]*/**/*.md"
  - "**/*[-_]draft[-_]*/**/*.md"
  - "**/*[-_]reply[-_]*/**/*.md"
  - "q-system/output/linkedin-*/**/*.md"
  - "q-system/output/medium-*/**/*.md"
  - "q-system/output/substack-*/**/*.md"
---

Rule-ID: RULE-2026-11-30-SCOPE-VOICELOOP
Enforced by: ~/projects/kipi-system/q-system/.q-system/tests/test_rule_path_scope.py
That is the skeleton's own test, `q-system/.q-system/tests/test_rule_path_scope.py`, named by absolute path so an instance whose q-system lags its rules still finds it.

# Band lint anywhere: an advisory linter for the style half of the voice engine

Rule-ID: RULE-2026-11-18-VOICELOOP-NAMING
Enforced by: q-system/.q-system/scripts/test/test_voice_loop_naming.py

## Naming (ASK-5398)

Rule-ID: RULE-2026-11-26-VOICELOOP-NAMING-SECTION
Enforced by: q-system/.q-system/scripts/test/test_voice_loop_naming.py

`voiceloop-band-lint.py` and the word lists in `voice-lint.py`, `voice-substance-lint.py` and `voice-stop-gate.py` are advisory linters. No exit counts them as the voice check: band-lint exits 0 on every path, NOT CHECKED included, and a word list sees vocabulary only. The voice loop is the full path, `plugins/kipi-core/scripts/voice_full_gate.py` (`gate_draft --full`). A send is verified by that entry point through `voice-send-check.py`.

The voice engine is two halves. `voice-lint.py` owns banned vocabulary and
phrasing. `voiceloop` owns what vocabulary lists cannot see: measured style
BANDS, TEMPLATED SHAPES, and verbatim ECHO of the founder's corpus. Until
2026-08-29 only the first half ran on drafts, so "the voice engine fires on
drafts" was half true, and a half-run check reads exactly like a clean one.

`voiceloop-band-lint.py` is the missing half, wired PostToolUse on Edit/Write/
MultiEdit in BOTH `.claude/settings.json` and `settings-template.json`, so the
fleet updater ships the switch and not only the script. It self-scopes by
`tool_input.file_path` using `is_published_path` IMPORTED from `voice-lint.py`,
so both halves of one engine agree about what a draft is and neither can widen
its blast radius alone.

## Which subcommand runs (2026-09-29)

A draft whose path names a channel (`linkedin`, `x`/`twitter`, `substack`,
`medium`, `email`, `dm`, `reply`/`comment`, as a path segment or basename
prefix) runs `voiceloop review --channel <c>`: the score plus the gate roster
and the channel rules. Any other draft keeps `voiceloop score`. `review`
defaults to channel x and accepts an unknown channel silently, so a draft with
no channel in its path is never reviewed as a tweet. The table is
`CHANNEL_BY_PATH` in the hook. Measured 2026-09-29 across the registered
instances: 3363 drafts in scope, 1367 map to a channel, 1996 keep `score`.
Naming a draft with its channel is what buys it the full review.

## Why the status below is DETECTED and not ENFORCED

Measured 2026-08-29, not reasoned about. Across the 26 live instances in
`instance-registry.json`, 2577 files satisfy `is_published_path`. A 200-file
random sample was run through both halves: 122 of 200 (61%) produced at least
one finding. This hook ships fleet-wide, so exit 2 would block roughly 60% of
all draft writes on day one. A gate red on its own population gets switched
off, and a gate that is off protects nothing. Same call and same reason as
`coding-audhd.md` (ASK-132).

DETECTED means it runs on every draft write and surfaces findings as feedback,
and the write still lands. It exits 0 on every path, deliberately. Flipping it
to blocking is a founder decision made in the open, once the population is
clean enough to survive it.

## What the status does and does not cover

Rule-ID: RULE-2026-11-26-VOICELOOP-STATUS-COVERAGE
Enforced by: q-system/.q-system/scripts/test/test_voice_loop_naming.py

Read it narrowly. `test_voiceloop_band_lint.py` pins the hook's CONTRACT: that
it never blocks, that a finding is actually surfaced rather than swallowed, that
an out-of-scope path fast-exits, that the skip marker works, and that a missing
engine or missing corpus ANNOUNCES itself instead of passing quietly. It does
not pin voiceloop's scoring, which belongs to the public package.

Two measured limits, recorded because they bound what the silence means:

- The vocabulary branch INSIDE voiceloop is inert against this corpus. It prints
  "no `negative` list in lexicon.json" and checks nothing. That half is covered
  by `voice-lint.py`, which is why `voice-check` chains the two (sp-e1c6b26c).
- A corpus member scored against the corpus containing it always echoes itself.
  Corpus members are therefore skipped. This was a real false positive in the
  2026-08-29 sample, not a hypothetical.

Bypass one file deliberately with `<!-- voiceloop-band-lint-skip -->`.

```json
[
  {
    "clause": "Band lint anywhere: an advisory linter for the style half of the voice engine",
    "status": "DETECTED",
    "exec": "q-system/.q-system/scripts/voiceloop-band-lint.py",
    "config": ".claude/settings.json",
    "test": "q-system/.q-system/scripts/test/test_voiceloop_band_lint.py",
    "directives": 0
  }
]
```
