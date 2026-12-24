#!/usr/bin/env python3
"""Deterministic repair of a draft BEFORE the voice gate sees it.

It repairs what has one correct answer AND is a rule of his: the em dash and the slash in a
slash command. Nothing else (founder ruling 2026-12-24, ASK-6173).

why so little. It also raised his capitals, contracted his "did not", swapped "utilize" and
deleted "Furthermore,". None of those is a rule he made. He said on 2026-08-23 that his
writing is inconsistent, caps included, and a replay over 162 of his own pieces rewrote 55 of
them, 38 by a capital letter. A repair that rewrites his writing into tidier writing removes
the voice it was built to protect.

The layering it belongs to:

    deterministic repair (here) -> gate -> bounded LLM regenerate -> terminal action
"""
from __future__ import annotations

import importlib.util
import re

# NO PATH CONSTANTS LIVE HERE, deliberately (2026-09-05, package extraction slice 3b).
#
# This module used to resolve its config files and the voice linter script from
# __file__. Inside one deployment that is correct and invisible. Inside
# a package that ships fleet-wide it silently points every operator at whichever
# files happen to sit beside the code, which is the failure `voice_ref` already
# refuses by carrying no default corpus at all, and which `experience.match` refuses
# by taking its corpus directory as a required argument.
#
# So every loader below takes its path, and every entry point takes its data. There
# is no default and no fallback: a caller that forgets is a TypeError at the call
# site, never a silent read of the wrong operator's config. The deployment half is
# the deployment's own `pipeline/post_repair.py`, which binds them and keeps
# the old signatures, so that not one caller changed in this slice.

# THE DOUBLE DASH IS OUT OF POSTS TOO (founder-directed 2026-08-13, verbatim: "the
# post I liked had -- which is against the rules"). " -- " remains the house form
# for DOCS (CLAUDE.md language rules, unchanged); a published post carries neither
# the emdash nor its substitute. Measured before wiring, per the word-list scar:
# 0 of his 28 real X posts and 0 of his 19 writing samples use "--"; the only 5
# corpus hits are March-2026 LinkedIn drafts. An emdash therefore repairs to a
# comma (one correct answer stays one correct answer); an existing " -- " has no
# single correct replacement (comma, period, or recast), so it BLOCKS and routes
# to the reviser.
_EMDASH_RE = re.compile(r"[ \t]*—[ \t]*")
_DOUBLE_DASH_RE = re.compile(r"(?<![-\w])--(?![-\w])")

# `/q-foo` inside backticks trips the slash-command rule; the same token without the
# slash does not, and reads identically in prose ("run `q-assess`"). Meaning preserved.
_SLASH_CMD_RE = re.compile(r"`/(q-[a-z][a-z0-9-]*)`")

def _load_linter(linter_path):
    """Import voice-lint.py by path. It is a script, not a package."""
    spec = importlib.util.spec_from_file_location("voice_lint", linter_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def repair_emdash(text, linter):
    """`—` -> a comma. Posts carry neither the emdash nor " -- " (2026-08-13)."""
    repaired, count = _EMDASH_RE.subn(", ", text)
    repaired = repaired.replace(" ,", ",").replace(",\n", ",\n")
    changes = [f"emdash -> ',' x{count}"] if count else []
    return repaired, changes


def repair_slash_commands(text, linter):
    """`/q-foo` -> `q-foo`. The slash is the violation; the name is the meaning."""
    repaired, count = _SLASH_CMD_RE.subn(r"`\1`", text)
    changes = [f"dropped slash from slash-command x{count}"] if count else []
    return repaired, changes


def repair(text, allowlist=None, linter=None, mapping=None):
    """Return (repaired_text, [what changed]). Pure: never touches disk.

    `allowlist` and `mapping` fed the capital and word-swap repairs and are read by nothing
    now. They stay in the signature because every instance adapter passes them by position,
    and the engine reaches an instance by the daily copy, a day apart from its adapter."""
    changes = []
    for fix in (repair_emdash, repair_slash_commands):
        text, made = fix(text, linter)
        changes.extend(made)
    return text, changes


def instance_banned_phrases(path):
    """The instance's own banned phrases. [] when the file is missing.

    Silent without the file, `figure_gate`'s posture: every caller written before this
    sees no change, and a moved config costs one check rather than the whole run.
    `test_post_repair_instance_phrases.py` asserts the live file is present and carries
    its entries, so the degraded path cannot become the quiet normal.
    """
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        line = line.split("#", 1)[0].strip()
        if line:
            out.append(line.lower())
    return out


def check_instance_banned_phrases(text, path):
    """Violations for any instance-local banned phrase present in `text`.

    Emits rule `banned-phrase`, the SAME name the skeleton linter uses, on purpose: the
    reviser's `RULE_GUIDANCE["banned-phrase"]` already knows how to repair one, and a new
    rule name would fall through to the generic "fix exactly what the check describes"
    that starved slots the last time a rule arrived without guidance.
    """
    lowered = (text or "").lower()
    return [{"rule": "banned-phrase", "line": 1,
             "detail": f"banned phrase: {phrase!r}"}
            for phrase in instance_banned_phrases(path) if phrase in lowered]


def check_double_dash(text):
    """A published post carries no " -- " (founder-directed 2026-08-13; the emdash's
    doc-substitute is a docs convention, not a post one). Corpus-measured before
    wiring: 0 of 28 real X posts, 0 of 19 writing samples; see the constant above.
    BLOCKS rather than repairs: comma, period, or recast is a meaning call, so the
    reviser makes it with `RULE_GUIDANCE["double-dash"]`."""
    hits = len(_DOUBLE_DASH_RE.findall(text or ""))
    if not hits:
        return []
    return [{"rule": "double-dash", "line": 1,
             "detail": f"the post carries ' -- ' x{hits}. Posts use neither the emdash "
                       f"nor its doc substitute; replace each with a comma, a period, "
                       f"or recast the sentence."}]


def violations(text, linter, phrases_path):
    """Every blocking voice rule, from the linter and from this module.

    WARN_RULES are left out: the linter classes them as notes, and a note discards no post.
    `stats-citation` is returned all the same: the caller that sorts rows into notes and stops
    shows it as his note, and leaving it out here would lose it."""
    all_v = []
    for check, args in ((check_instance_banned_phrases, (text, phrases_path)),
                        (check_double_dash, (text,)),
                        (linter.check_emdash, (text,)),
                        (linter.check_banned_phrases, (text,)),
                        (linter.check_stats, (text,)),
                        (linter.check_slash_commands, (text,)),
                        (linter.check_rule_of_three, (text,))):
        try:
            all_v.extend(check(*args))
        except Exception as exc:      # a broken check must fail CLOSED, never silently
            all_v.append({"rule": "voice-lint-error", "line": 1,
                          "detail": f"{check.__name__} raised: {exc}"})
    warn = getattr(linter, "WARN_RULES", frozenset()) - {"stats-citation"}
    return [v for v in all_v if v.get("rule") not in warn]


if __name__ == "__main__":
    import sys
    # The engine cannot know where a deployment keeps its linter (the public mirror has
    # no q-system/), so the linter path is an argument. It used to call repair(text)
    # with 1 of 4 arguments and raised TypeError on every run (PR #475 review).
    if len(sys.argv) != 3:
        print("usage: post_repair.py <file> <path/to/voice-lint.py>", file=sys.stderr)
        raise SystemExit(2)
    with open(sys.argv[1], encoding="utf-8") as fh:
        original = fh.read()
    cli_linter = _load_linter(sys.argv[2])
    fixed, what = repair(original, None, cli_linter)
    found = violations(fixed, cli_linter, "")
    # violations() returns the statistics row for its callers to sort. Here it is a note:
    # voice-lint.py passes the same draft, and this command must not disagree with it.
    notes = [v for v in found if v.get("rule") in getattr(cli_linter, "WARN_RULES", ())]
    left = [v for v in found if v not in notes]
    for line in what:
        print(f"  repaired: {line}")
    for row in notes:
        print(f"  note: {row.get('detail')}")
    print(f"  blocking violations remaining after repair: {len(left)}")
    raise SystemExit(1 if left else 0)
