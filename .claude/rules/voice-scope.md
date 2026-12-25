---
description: What needs the founder's voice and what never does, one definition the voice gates read
paths:
  - "q-system/.q-system/scripts/voice-*.py"
  - "q-system/.q-system/data/voice-*"
  - "plugins/kipi-core/skills/founder-voice/**"
  - "**/voice-scope*"
  - "**/voice_scope*"
---

Rule-ID: RULE-2026-12-01-VSCOPE
Enforced by: ~/projects/kipi-system/q-system/.q-system/tests/test_voice_scope_skeleton.py
Scope pinned by `test_rule_path_scope.py`: this rule is path-scoped, not always-on.

**What needs the founder's voice: one definition (2026-12-01)**

Founder ruling, 2026-12-01, verbatim: "Writing search terms on websites does not need to go in my voice in any way."

- Words need the founder's voice when they leave this machine to a person who will read them as written by the founder. The founder-voice skill description carries the same sentence, and so does the `definition` field of any instance voice-scope registry.
- Never in scope: lookup (search boxes, filters, logins, navigation) and internal text (notes, private pages, case files, evidence, archives, replies to the founder).
- The Stop gate narrows to set-off drafts (`=== DRAFT ===` sections, and fences or quotes under publish framing) only in an instance that carries `q-system/.q-system/data/voice-scope-lint.json` with `{"narrow": true}`. No file, or any other content, keeps the whole-message lint. The skeleton ships no such file. The file is the declaration; nothing infers it from settings or paths (`voice_scope_active` in `voice-stop-gate.py`).
- The voice loader reads writing intent, not single words (`voice-dna-loader.py`).
