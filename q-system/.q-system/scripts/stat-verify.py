#!/usr/bin/env python3
"""
stat-verify.py — deterministic verification of numeric and source-cited
claims in agent-pipeline bus content + published markdown against the
instance's canonical stat registry.

Background: on 2026-05-21 the morning content pipeline shipped a tweet
claiming "SIEMs are missing 76% of ATT&CK coverage" while the canonical
fact (CardinalOps 2025) is "21% coverage / data for 90%+". The compliance
reviewer agent signed it off because it pattern-matched tone, not stats.
This script closes that gap with a closed-world lookup against
canonical/stat-registry.json.

Scope:
    PostToolUse hook on Edit|Write|MultiEdit. Self-scopes by path.
    In-scope paths (PUBLISHED surfaces only):
      - **/agent-pipeline/bus/**/*.json  (agent-produced content)
      - **/output/*-post-*.md
      - **/output/*-draft-*.md
      - **/output/linkedin-*.md / medium-*.md / substack-*.md
      - **/output/articles/**.md
    NOT in scope: **/marketing/**.md — templates and guardrails are authoring
    instruction, not published content (ASK-339; see IN_SCOPE_PATTERNS).
    For JSON files, only content fields are inspected (keys that look like
    draft/body/text/comment/thread/post/reply/hot_take/message/dm).
    Pipeline metadata files (_meta.json, preflight.json, state-checksums.json,
    schemas, etc.) are out of scope.

Exit codes:
    0 — clean, out-of-scope, or no registry reachable (hook mode degrades on
        absence and says so on stderr; see hook_mode for why).
    2 — at least one numeric or source claim could not be matched against
        the canonical stat-registry and no inline opt-out was present. Also
        CLI mode with no registry reachable: an explicit request to verify is
        answered, never silently passed.

Opt-outs:
    - Inline tag {{UNVALIDATED}} or {{NEEDS_PROOF}} within 80 chars before
      or after the claim suppresses that single claim.
    - File-level marker  stat-verify-skip  (in any line) suppresses the
      whole file.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import sys
from datetime import date as _date
from pathlib import Path


# ---------------------------------------------------------------------------
# Scope
# ---------------------------------------------------------------------------

IN_SCOPE_PATTERNS = [
    re.compile(r"agent-pipeline/bus/[^/]+/[^/]+\.json$"),
    re.compile(r"output/articles/.*\.md$"),
    re.compile(r"output/.*-post-.*\.md$"),
    re.compile(r"output/.*-draft-.*\.md$"),
    re.compile(r"output/(linkedin|medium|substack)-.*\.md$"),
    re.compile(r"marketing/assets/.*\.md$"),
]

# Why only marketing/ASSETS and not all of marketing/ (ASK-339, measured
# 2026-11-29, narrowed again on PR #940 review):
# `marketing/.*\.md$` used to be in that list. Run against this repo's own 27
# in-scope markdown files it produced 4 of the 6 refusals, and all four were
# false positives -- "7-10 days" (a follow-up cadence in
# templates/cold-outreach.md), "2-3x" (a posting cadence), "2 weeks" (a PRD
# observation window), "7+ days" (a loop age in a schema doc). Every one of
# those four was under marketing/TEMPLATES, which holds authoring INSTRUCTION
# read by a writer and never published.
#
# Dropping the whole subtree over-corrected. marketing/assets/ is the opposite
# kind of file: ARCHITECTURE.md calls it reusable marketing content, and
# /q-market-assets writes a stats-sheet and proof-points into it -- numbers
# meant to be quoted outward, which is the 2026-05-21 defect class exactly.
# None of the measured false positives came from it. So assets are in scope and
# templates, guardrails and themes stay out.

# Bus files that are either pipeline metadata OR ingestion (scraped third-party
# content). Either way, they are NOT founder-authored content and must not be
# gated on canonical stats.
BUS_METADATA_BASENAMES = {
    # Pipeline metadata
    "_meta.json",
    "preflight.json",
    "state-checksums.json",
    "energy.json",
    "step-8-gate.json",
    "step-11-gate.json",
    "daily-checklists.json",
    "ladder-patch.json",
    "icp-rejected.json",
    "copy-diffs.json",
    "stat-verify-blocks.json",
    "canonical-digest.json",
    "compliance.json",
    "copy-review.json",
    "loop-review.json",
    "behavioral-signals.json",
    "post-visuals.json",
    "leads.json",
    "icp-discovery.json",
    "linkedin-posts.json",
    "notion-push.json",
    "weekly-rollup.json",
    # Ingestion / third-party content (not authored by founder)
    "calendar.json",
    "gmail.json",
    "notion.json",
    "prospect-activity.json",
    "reddit-discovery.json",
    "reddit-fetch-raw.json",
    "reddit-fetch-spec.json",
    "meeting-prep.json",
}

# File-name prefixes that mark ingestion content.
INGESTION_PREFIXES = ("reddit-", "gmail-", "calendar-")

# JSON keys whose string values are content the user / audience will see.
# Substring match (case-insensitive) — generous on purpose so new content
# fields don't bypass the gate when an agent invents a name.
CONTENT_KEY_SUBSTRINGS = (
    "draft",
    "body",
    "text",
    "comment",
    "thread",
    "post",
    "reply",
    "hot_take",
    "hot-take",
    "message",
    "dm",
    "subject",
    "headline",
    "caption",
    "tweet",
    "blurb",
    "linkedin",
    "x_",
)

# JSON keys whose value is THIRD-PARTY content the pipeline ingested verbatim:
# a prospect's own DM, their own post, their own LinkedIn headline. Never
# linted, in any file.
#
# Scar (sp-21328c95, ASK-339, PR #940 review). The ingestion exclusion was
# FILE-level -- BUS_METADATA_BASENAMES, whose own comment says ingested
# third-party content "must not be gated on canonical stats". Bus files are not
# homogeneous, so a file-level list cannot express that, and it failed in both
# directions at once:
#
#   * FALSE POSITIVE. `linkedin-dms.json` is not on the list, and every content
#     field it declares is inbound: `last_message_text` and `thread_summary`
#     are what the prospect wrote, `connection_request_context` is the note
#     they sent. Those names match "message", "text" and "thread", so the hook
#     refused the pipeline's own ingestion write over a stat a prospect
#     claimed. Same for `post_full_text` in `hitlist.json`.
#   * FALSE NEGATIVE, the costly direction. Adding those files to the list to
#     fix it would have silenced the gate on the founder-authored fields in the
#     SAME file: `actions[].copy` in hitlist.json, `linkedin_draft` / `x_draft`
#     / `reddit_draft.comment` in signals.json, `matches[].draft_dm` in
#     connection-mining.json. The 2026-05-21 scar was a published tweet, so
#     that would have removed the gate from the surface it exists for.
#
# So the exclusion is keyed, not filed. Each key below was read off the bus
# schema that declares it (`agent-pipeline/schemas/`), not guessed:
# `headline` appears in exactly one schema, connection-mining `matches[]`,
# where it is the prospect's own LinkedIn headline -- measured 2026-12-05
# across all 30 schemas, so it is unambiguous today. A FOUNDER-authored
# `headline` key added to a bus file later would be ungated and nothing here
# would say so; that is the cost of the exact form, recorded rather than
# hidden.
INGESTED_KEY_EXACT = {
    "last_message_text",
    "thread_summary",
    "connection_request_context",
    "full_post_text",
    "post_full_text",
    "headline",
}

# JSON keys that ARE founder-authored content but match no substring above.
# Exact, never substring: `copy` is the founder's outbound comment in
# `hitlist.actions[]` and must be gated, while `copyBlocks` in
# schedule-data.schema.json is the day's schedule layout and must not be. A
# substring entry would have caught both (measured 2026-12-05: those are the
# only two keys containing "copy" in any bus schema).
#
# Found by the control test for the scar above: the fix for the false positive
# asserted that `actions[].copy` in the same file still refuses, and it did
# not. "copy" matches none of CONTENT_KEY_SUBSTRINGS, so the single most
# published field in the engagement pipeline was never linted, while the
# prospect's post next to it was -- the classification was inverted on both
# keys of one record.
CONTENT_KEY_ALLOW_EXACT = {
    "copy",
}

# JSON keys to NEVER lint even if they match CONTENT_KEY_SUBSTRINGS — these
# are template / config / pointer fields, not user-facing content.
CONTENT_KEY_DENY_EXACT = {
    "evergreen_used",
    "angle_source",
    "format",
    "auto_fail_check",
    "performance_note",
    "first_hour_comment_plan",
    "source_file",
    "item_id",
    "note",
    "rule",
    "recommendation",
    "source",
    "id",
}


# ---------------------------------------------------------------------------
# Extraction patterns
# ---------------------------------------------------------------------------

# Percentages: not part of a longer number (no leading digit or dot), digits,
# optional decimal, optional whitespace, %.
PERCENT_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*%")

# Dollars: $ then digits with optional decimal and K/M/B suffix (and +).
# Range form (e.g. $25-75K) captured as a single token so the upper bound
# is verified, not silently dropped.
DOLLAR_RE = re.compile(r"\$\d+(?:\.\d+)?(?:-\d+(?:\.\d+)?)?[KMB]?\+?(?![\w])")

# Multipliers: e.g. 3x, 4-5x
MULTIPLIER_RE = re.compile(r"\b\d+(?:-\d+)?x\b", re.IGNORECASE)

# Quantitative duration claims: only fire when the duration has a `+`
# (quantity claim like "40+ hours") OR a "-N" range (like "$25-75K"), OR is
# paired with a benchmark verb / measurement context within ~40 chars.
#
# Why: narrative durations ("got 20 minutes next week", "38 days since last
# touch") are not stat-shaped claims. The verifier is meant to gate
# industry-benchmark numerics, not conversational time references.
DURATION_RE = re.compile(
    r"\b(\d+(?:\.\d+)?(?:\+|\-\d+)?)\s+"
    r"(hours?|hrs?|days?|months?|years?|seconds?|weeks?)\b",
    re.IGNORECASE,
)

BENCHMARK_CONTEXT_RE = re.compile(
    r"\b(average|median|takes|took|spent|spends|spend|costs?|costing|fully\s+loaded|"
    r"attackers?\s+(?:exploit|need)|exploit\s+in|remediat\w+|tenure|advisor(?:y|ies)|"
    r"breach|response|sla|throughput|p99|p95|baseline|industry|study|survey|"
    r"report|reports|per\s+year|per\s+month|per\s+week|/yr|/year|/mo|/month|/wk)\b",
    re.IGNORECASE,
)

# Count claims: numbers paired with canonical countable nouns common in
# security-content artifacts (instance-tunable via the registry).
COUNT_RE = re.compile(
    r"\b(\d+(?:\+|\-\d+)?)\s+"
    r"(handoffs?|advisories|artifacts|folders?|teams?|input\s+types?|"
    r"engineers?|analysts?|advisories?|files?|alerts?|detections?|"
    r"rules?|sources?|incidents?)\b",
    re.IGNORECASE,
)

# Named sources whose attribution should be verified against the registry
# whenever they appear paired with a numeric claim.
NAMED_SOURCE_RE = re.compile(
    r"\b(CardinalOps|Mandiant|Verizon\s+DBIR|IBM(?:\s+Cost\s+of)?|Gartner|"
    r"Forrester|IDC|Ponemon|CrowdStrike(?:\s+Global)?|"
    r"Microsoft\s+Digital\s+Defense|IANS|Bain|SANS|Edgescan|Deepstrike|"
    r"Nagomi|Sapio|NDSS|Bessemer|YC(?:\s+W\d+)?)\b",
    re.IGNORECASE,
)

# Inline opt-out tags.
UNVALIDATED_RE = re.compile(
    r"\{\{(?:UNVALIDATED|NEEDS_PROOF|NEEDS_SOURCE)\}\}",
    re.IGNORECASE,
)
SKIP_MARKER = "stat-verify-skip"

# Strip code fences + inline code before claim extraction.
CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")

OPT_OUT_PROXIMITY = 80  # chars before/after a claim to scan for opt-out tag


# ---------------------------------------------------------------------------
# Registry lookup
# ---------------------------------------------------------------------------

def find_registry(start_path: Path) -> Path | None:
    """Locate canonical/stat-registry.json.

    Priority:
      1. STAT_REGISTRY_PATH env var (explicit override; if set and not a
         readable file, this also clamps the lookup — no fallback walk).
      2. Walk down from start_path's parents looking for the file.
    """
    env = os.environ.get("STAT_REGISTRY_PATH")
    if env is not None:
        p = Path(env)
        return p if p.is_file() else None

    # Walk up from the file's directory, checking only the direct
    # `canonical/stat-registry.json` under each ancestor. rglob would descend
    # into unrelated subtrees (sibling repos, other instances) and could
    # satisfy lookup with the wrong registry.
    #
    # Stop the walk at an instance-root boundary: a directory containing a
    # `.git` directory is the outer edge of "this instance". Without this,
    # an instance that lacks its own registry would silently fall through to
    # a parent workspace registry — Codex called this "silent fallback to an
    # ancestor" and it violates fail-closed portability.
    here = start_path.resolve()
    if here.is_file():
        here = here.parent
    for parent in [here, *here.parents]:
        candidate = parent / "canonical" / "stat-registry.json"
        if candidate.is_file():
            return candidate
        # Instance-root sentinel: do not walk beyond the .git boundary.
        if (parent / ".git").exists():
            return None
    return None


def load_registry(path: Path) -> dict:
    with path.open() as f:
        return json.load(f)


def load_usable_registry(path: Path) -> tuple[dict | None, str | None]:
    """Load the registry and say whether it can actually verify anything.

    Returns (registry, None) when usable, or (None, reason) when it is not.

    Scar (ASK-339, PR #940 review, both majors): a MISSING registry degraded,
    but a registry that was PRESENT and yielded nothing did not. Three states
    reached the lint with an empty approved set and refused every numeric in
    every in-scope write:

      - a hand-written `{}` or `{"stats": []}` stub, the obvious first step for
        a curator, and the only route in: `kipi update` excludes `canonical/`
        and `stat-registry-extract.py --audit-all` reports drift rather than
        drafting a file, so hand-editing is how a registry comes to exist;
      - a shape mismatch (`stats` a dict, or entries without
        `approved_numerics`), which the same hand-editing produces;
      - malformed JSON, which was not even a refusal -- it was an unhandled
        JSONDecodeError, exit 1, on every in-scope edit.

    A registry that cannot verify is the same condition as no registry: there
    is nothing for a claim to contradict. So all three degrade the way absence
    does, and the reason names which one it was, because "no approved numerics"
    and "not valid JSON" need different fixes from the curator.
    """
    try:
        registry = load_registry(path)
    except json.JSONDecodeError as e:
        return None, f"{path} is not valid JSON ({e})"
    except OSError as e:
        return None, f"{path} could not be read ({e})"

    if not isinstance(registry, dict):
        return None, f"{path} is a {type(registry).__name__}, not a JSON object"

    stats = registry.get("stats")
    if not isinstance(stats, list) or not stats:
        return None, f"{path} has no `stats` list"

    approved, phrasings = build_lookup_indexes(registry)
    if not approved and not phrasings:
        return None, (
            f"{path} yields no approved numerics and no canonical phrasings "
            f"({len(stats)} stat entr{'y' if len(stats) == 1 else 'ies'}; each "
            "needs `approved_numerics` and/or `canonical_phrasings`)"
        )
    return registry, None


def build_lookup_indexes(registry: dict) -> tuple[set[str], list[tuple[str, str]]]:
    """
    Build two structures:
      - approved_numerics: a set of literal strings approved at any registry
        entry (e.g. {"21%", "90%", "13%", "$56M", "40 seconds"}).
      - phrasings: a list of (lowercased phrase, stat id) tuples for
        substring-based phrasing checks.
    """
    # Tolerant of a hand-edited registry, which is the only kind there is:
    # `kipi update` excludes canonical/ and the extractor does not draft one,
    # so every field here may be absent or the wrong type. A malformed entry
    # contributes nothing instead of raising -- load_usable_registry() then
    # sees an empty index and degrades, which is a readable note rather than a
    # traceback on every in-scope edit (ASK-339, PR #940 review).
    approved: set[str] = set()
    phrasings: list[tuple[str, str]] = []
    stats = registry.get("stats")
    for stat in stats if isinstance(stats, list) else []:
        if not isinstance(stat, dict):
            continue
        numerics = stat.get("approved_numerics")
        for n in numerics if isinstance(numerics, list) else []:
            if isinstance(n, str) and n.strip():
                approved.add(n.strip())
        stat_id = stat.get("id")
        if not isinstance(stat_id, str):
            continue
        canonical = stat.get("canonical_phrasings")
        for p in canonical if isinstance(canonical, list) else []:
            if isinstance(p, str) and p.strip():
                phrasings.append((p.lower().strip(), stat_id))
    return approved, phrasings


def normalize_numeric_token(token: str) -> set[str]:
    """Return the set of representations to look up for a single matched token."""
    t = token.strip()
    variants = {t}
    # "21%" <-> "21 %"
    if "%" in t:
        digits = t.replace("%", "").strip()
        variants.add(digits + "%")
        variants.add(digits + " %")
    # "$25-75K" <-> "$25K" "$75K" "$25" "$75"
    if t.startswith("$"):
        rest = t[1:]
        if "-" in rest:
            for piece in rest.split("-"):
                variants.add("$" + piece)
        variants.add(t.rstrip("K").rstrip("M").rstrip("B"))
    return variants


# ---------------------------------------------------------------------------
# Content extraction
# ---------------------------------------------------------------------------

def collect_content_strings_from_json(obj) -> list[str]:
    """Recursively collect strings under content keys.

    `deny_path` used to be a parameter here. It was accumulated on every
    descent and never read by anything, and the single caller never passed it,
    so it was dead API surface that read as a path-aware guard the walk did not
    have. Dropped with the keyed descent below (sp-21328c95).
    """
    out: list[str] = []

    def is_content_key(key: str) -> bool:
        # Order is the classification, not a style choice (sp-21328c95).
        # Ingested third-party content first: it is the strongest signal and
        # outranks a substring match, which is how `last_message_text` used to
        # be linted via "message". Then the template/config deny. Then the
        # exact allow, which exists for keys the substrings miss (`copy`).
        if key in INGESTED_KEY_EXACT:
            return False
        if key in CONTENT_KEY_DENY_EXACT:
            return False
        if key in CONTENT_KEY_ALLOW_EXACT:
            return True
        kl = key.lower()
        return any(sub in kl for sub in CONTENT_KEY_SUBSTRINGS)

    # `under_content` carries "an ancestor key was a content key" down the walk.
    # It replaces an unconditional collect-everything descent (sp-21328c95).
    #
    # Scar: a CONTAINER key that matched a substring collapsed its whole subtree
    # into unkeyed strings, so no key-level rule below it could apply.
    # `linkedin-dms.json` is the measured case -- its top-level key is `dms`,
    # and "dm" is a substring of "dms", so the entire DM array was collected
    # verbatim and every ingestion key inside it (`last_message_text`,
    # `thread_summary`) was classified by its ancestor instead of by itself.
    # Excluding those keys fixed nothing while this descent existed: the keyed
    # pass never ran on them. "linkedin" is a substring too, so any future
    # `linkedin_*` container has the same shape.
    #
    # So the descent stays keyed all the way down. A dict under a content key
    # re-classifies each of its own keys, and an ingestion or template key
    # there still wins. Bare strings in a list under a content key are still
    # collected -- that is the `x_thread: ["...", "..."]` form, which has no
    # key of its own to classify and is the reason the old branch existed.
    def walk(node, under_content: bool) -> None:
        if isinstance(node, dict):
            for raw_key, value in node.items():
                key = str(raw_key)
                # A deny or ingestion key prunes its subtree even when an
                # ancestor was a content key: the nearest key wins.
                if key in INGESTED_KEY_EXACT or key in CONTENT_KEY_DENY_EXACT:
                    continue
                keyed = is_content_key(key)
                if isinstance(value, str):
                    if keyed or under_content:
                        out.append(value)
                else:
                    walk(value, under_content or keyed)
        elif isinstance(node, list):
            for item in node:
                if isinstance(item, str):
                    if under_content:
                        out.append(item)
                else:
                    walk(item, under_content)

    walk(obj, False)
    return out


def strip_code(text: str) -> str:
    text = CODE_FENCE_RE.sub("", text)
    text = INLINE_CODE_RE.sub("", text)
    return text


# ---------------------------------------------------------------------------
# Claim extraction
# ---------------------------------------------------------------------------

def extract_claims(text: str) -> list[tuple[str, int]]:
    """Return list of (token, start_index) for each numeric / source claim."""
    out: list[tuple[str, int]] = []

    for m in PERCENT_RE.finditer(text):
        out.append((m.group(0).strip(), m.start()))
    for m in DOLLAR_RE.finditer(text):
        out.append((m.group(0).strip(), m.start()))
    for m in MULTIPLIER_RE.finditer(text):
        out.append((m.group(0).strip(), m.start()))
    for m in DURATION_RE.finditer(text):
        token = m.group(0).strip()
        # Tolerate narrative durations: only flag when the number has a
        # quantity marker (+ or range) OR there's industry/benchmark context
        # within ~50 chars on either side.
        has_quantity_marker = "+" in token or "-" in m.group(1)
        if not has_quantity_marker:
            lo = max(0, m.start() - 50)
            hi = min(len(text), m.end() + 50)
            if not BENCHMARK_CONTEXT_RE.search(text[lo:hi]):
                continue
        out.append((token, m.start()))
    for m in COUNT_RE.finditer(text):
        out.append((m.group(0).strip(), m.start()))
    # Named sources only fire when paired with a numeric within ~80 chars.
    # "CrowdStrike artifact" (product name) is not a stat claim; "CrowdStrike
    # report says 74%" is.
    numeric_finder = re.compile(r"\d+(?:\.\d+)?(?:\s*%|\s*hours?|\s*days?|x\b)|\$\d+")
    for m in NAMED_SOURCE_RE.finditer(text):
        lo = max(0, m.start() - 80)
        hi = min(len(text), m.end() + 80)
        if numeric_finder.search(text[lo:hi]):
            out.append((m.group(0).strip(), m.start()))

    return out


def is_opted_out(text: str, claim_start: int) -> bool:
    """Check if a {{UNVALIDATED}}/{{NEEDS_PROOF}} tag is within OPT_OUT_PROXIMITY chars."""
    lo = max(0, claim_start - OPT_OUT_PROXIMITY)
    hi = min(len(text), claim_start + OPT_OUT_PROXIMITY)
    return bool(UNVALIDATED_RE.search(text[lo:hi]))


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

def verify_claim(token: str, approved: set[str], phrasings: list[tuple[str, str]],
                 context: str) -> tuple[bool, str | None]:
    """
    Return (passed, matched_stat_id).

    A claim passes if:
      - Its normalized token is in the approved_numerics set, OR
      - The surrounding ~120-char context contains any canonical phrasing
        substring (lowercased).
    """
    variants = {v.lower() for v in normalize_numeric_token(token)}
    for variant in variants:
        if variant in approved or token.strip() in approved:
            return True, None  # numeric-only match — no stat id needed

    # Phrasing match must contain the token itself, not just any approved
    # phrasing from the same context. Otherwise an unapproved number can be
    # laundered by adjacent canonical wording — e.g. "21% / 76%" both
    # passing because "21%" is in the phrasing string.
    ctx_lower = context.lower()
    for phrase, stat_id in phrasings:
        if not phrase or phrase not in ctx_lower:
            continue
        if any(v in phrase for v in variants):
            return True, stat_id

    return False, None


def lint_text(text: str, approved: set[str], phrasings: list[tuple[str, str]]) -> list[dict]:
    """Return list of violations (each is a dict with token, context, reason)."""
    if SKIP_MARKER in text:
        return []

    prose = strip_code(text)
    violations: list[dict] = []

    for token, start in extract_claims(prose):
        if is_opted_out(prose, start):
            continue
        lo = max(0, start - 60)
        hi = min(len(prose), start + len(token) + 60)
        context = prose[lo:hi]
        passed, _ = verify_claim(token, approved, phrasings, context)
        if not passed:
            violations.append({
                "token": token,
                "context": context.strip(),
                "reason": (
                    f"'{token}' not found in canonical/stat-registry.json "
                    f"approved_numerics or canonical_phrasings"
                ),
            })
    return violations


def lint_file(file_path: Path, registry: dict) -> list[dict]:
    """Lint a single file. Returns violations."""
    approved, phrasings = build_lookup_indexes(registry)

    try:
        raw = file_path.read_text()
    except (OSError, UnicodeDecodeError) as e:
        # Fail closed: an unreadable in-scope file is a violation, not a
        # silent skip. Hook caller sees this as exit 2 with stderr context.
        return [{
            "token": "<unreadable>",
            "context": f"{file_path.name}: {type(e).__name__}",
            "reason": f"cannot read file ({e}); failing closed",
        }]

    if SKIP_MARKER in raw:
        return []

    if file_path.suffix == ".json":
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            return [{
                "token": "<malformed-json>",
                "context": f"{file_path.name}: {e.msg} at line {e.lineno} col {e.colno}",
                "reason": "malformed JSON; failing closed (cannot lint content)",
            }]
        content_strings = collect_content_strings_from_json(data)
    else:
        content_strings = [raw]

    violations: list[dict] = []
    for s in content_strings:
        violations.extend(lint_text(s, approved, phrasings))
    return violations


# ---------------------------------------------------------------------------
# Path scope
# ---------------------------------------------------------------------------

def is_in_scope(file_path: str) -> bool:
    fp = file_path.replace("\\", "/")
    base = os.path.basename(fp)
    if base in BUS_METADATA_BASENAMES:
        return False
    if any(base.startswith(p) for p in INGESTION_PREFIXES):
        return False
    # bus schemas are not content
    if "/agent-pipeline/schemas/" in fp:
        return False
    for pattern in IN_SCOPE_PATTERNS:
        if pattern.search(fp):
            return True
    return False


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def format_report(file_path: str, violations: list[dict]) -> str:
    lines = [f"stat-verify: {len(violations)} unverified claim(s) in {file_path}", ""]
    for v in violations:
        lines.append(f"  • {v['token']}")
        lines.append(f"    context: …{v['context']}…")
        lines.append(f"    {v['reason']}")
        lines.append("")
    lines.append("Fixes:")
    lines.append("  1. Match a canonical phrasing from your instance's canonical/stat-registry.json, OR")
    lines.append("  2. Tag the claim with {{UNVALIDATED}} inline (intentional unverified), OR")
    lines.append("  3. Add the claim to canonical first, then regenerate the registry.")
    lines.append("  4. File-level bypass: add  stat-verify-skip  anywhere in the file.")
    return "\n".join(lines)


def _find_bus_dir_for_target(target_path: Path) -> Path | None:
    """Walk up from the target file looking for a `.q-system/agent-pipeline/bus`
    in the target's own instance tree. Stops at .git boundary.

    Anchoring the audit log to the TARGET's instance (not the registry's
    instance) means a STAT_REGISTRY_PATH that points elsewhere does not
    misroute audit entries.
    """
    here = target_path.resolve()
    if here.is_file():
        here = here.parent
    for parent in [here, *here.parents]:
        candidate = parent / ".q-system" / "agent-pipeline" / "bus"
        if candidate.is_dir():
            return candidate
        if (parent / ".git").exists():
            return None
    return None


def append_block_log(file_path: str, violations: list[dict]) -> None:
    """Append today's blocks to bus/{YYYY-MM-DD}/stat-verify-blocks.json
    inside the TARGET file's instance tree.

    Best-effort: log write failures (permission, missing dir, malformed
    existing file) are caught and warned to stderr but never override the
    caller's exit-2 contract.
    """
    target = Path(file_path)
    bus_root = _find_bus_dir_for_target(target)
    if bus_root is None:
        return
    today = _date.today().isoformat()
    bus_dir = bus_root / today
    if not bus_dir.exists():
        return
    log_path = bus_dir / "stat-verify-blocks.json"
    entry = {
        "ts": today,
        "file_path": file_path,
        "violations": violations,
    }
    # The read-modify-write is held under an exclusive flock on the log file
    # itself. Measured (ASK-339, PR #940 review): 6 parallel refusals in one
    # bus dir recorded 3, because each process read the list before any of them
    # wrote it and the last writer won. A hook on Edit|Write|MultiEdit is
    # exactly the thing that runs several at once, so the lost entries were the
    # audit trail of a real refusal burst.
    #
    # flock is advisory and per-open-file-description, so the SAME handle is
    # used to read and to write, and the file is opened "a+" (create, keep
    # bytes) rather than "w" -- "w" truncates before the lock is taken.
    try:
        with log_path.open("a+") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                fh.seek(0)
                raw = fh.read()
                existing: list = []
                if raw.strip():
                    try:
                        existing = json.loads(raw)
                        if not isinstance(existing, list):
                            existing = []
                    except json.JSONDecodeError:
                        existing = []
                existing.append(entry)
                fh.seek(0)
                fh.truncate()
                fh.write(json.dumps(existing, indent=2))
                fh.flush()
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError as e:
        print(
            f"stat-verify: warning, audit log write failed ({e}); violation "
            "still reported via stderr / exit 2.",
            file=sys.stderr,
        )


# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------

def hook_mode() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    tool_name = payload.get("tool_name", "")
    if tool_name not in ("Edit", "Write", "MultiEdit"):
        sys.exit(0)

    file_path = payload.get("tool_input", {}).get("file_path", "")
    if not file_path or not is_in_scope(file_path):
        sys.exit(0)

    fp = Path(file_path)
    if not fp.exists():
        sys.exit(0)

    registry_path = find_registry(fp)
    if registry_path is None:
        # No registry = DEGRADE here, with the note still printed. Writers
        # refuse on a claim that contradicts the registry; with no registry
        # there is nothing to contradict, so absence is a configuration note,
        # not a hazard.
        #
        # Scar (ASK-339, 2026-11-29): this branch used to exit 2, and it is the
        # one reason the engine sat unwired for four months. The hook is wired
        # in settings-template.json, so it ships to every instance. `canonical/`
        # is an INSTANCE_OWNED_SUBTREES entry that `kipi update` excludes, and
        # stat-registry-extract.py deliberately does not auto-write entries
        # ("auto-extraction can't fully replace curation"), so neither the
        # skeleton nor any script can put a registry in an instance. Measured
        # 2026-07-23: 1 of 24 instances had one. Exit 2 here would have made
        # every in-scope content write in the other 23 a refusal -- a gate red
        # on its own population, which is how a gate gets switched off and then
        # protects nothing.
        #
        # CLI mode (below) still exits 2 on the same condition, on purpose:
        # running the verifier by hand is a deliberate request to verify, and
        # answering it with silence is the lie this script exists to prevent.
        print(
            "stat-verify: no canonical/stat-registry.json found for "
            f"{file_path} — not verified. Create the registry to turn "
            "verification on for this instance.",
            file=sys.stderr,
        )
        sys.exit(0)

    registry, unusable = load_usable_registry(registry_path)
    if unusable is not None:
        # Same condition as absence: nothing to contradict. See
        # load_usable_registry() for why a present-but-empty registry used to
        # refuse every numeric instead of degrading.
        print(
            f"stat-verify: {unusable} — {file_path} not verified. Fix the "
            "registry to turn verification on for this instance.",
            file=sys.stderr,
        )
        sys.exit(0)

    violations = lint_file(fp, registry)
    if not violations:
        sys.exit(0)

    print(format_report(file_path, violations), file=sys.stderr)
    append_block_log(file_path, violations)
    sys.exit(2)


def cli_mode(file_path: str) -> None:
    fp = Path(file_path)
    if not fp.exists():
        print(f"stat-verify: {file_path} does not exist", file=sys.stderr)
        sys.exit(1)

    registry_path = find_registry(fp)
    if registry_path is None:
        # Align with hook mode: missing registry is a fail-closed condition
        # (exit 2), not a generic error (exit 1). Acceptance criterion is
        # "verifier exits 2 when no canonical/stat-registry.json is found".
        # No STAT_VERIFY_BOOTSTRAP hatch is named here any more: its only
        # implementation was deleted when hook mode became an unconditional
        # degrade, so the old message told the reader to set a variable that
        # changed nothing (ASK-339, PR #940 review).
        print(
            "stat-verify: no canonical/stat-registry.json found for "
            f"{file_path}. Create the registry to verify this file; the "
            "PostToolUse hook degrades to a notice until one exists.",
            file=sys.stderr,
        )
        sys.exit(2)

    registry, unusable = load_usable_registry(registry_path)
    if unusable is not None:
        # CLI mode is a deliberate request to verify, so an unusable registry
        # is answered with 2 and the reason, never with silence.
        print(f"stat-verify: {unusable}; cannot verify {file_path}",
              file=sys.stderr)
        sys.exit(2)

    violations = lint_file(fp, registry)
    if not violations:
        print(f"stat-verify: clean ({file_path})")
        sys.exit(0)
    print(format_report(file_path, violations))
    sys.exit(2)


def self_test() -> None:
    """Run built-in fixtures. Exit 0 = all pass, 1 = failure."""
    fake_registry = {
        "stats": [
            {
                "id": "siem-attack-coverage",
                "approved_numerics": ["21%", "90%", "90%+", "79%"],
                "canonical_phrasings": [
                    "SIEMs cover 21% of ATT&CK",
                    "data for 90%",
                    "missing 79% of ATT&CK",
                ],
            },
            {
                "id": "translation-handoffs",
                "approved_numerics": ["42", "7", "6"],
                "canonical_phrasings": [
                    "42 handoffs",
                    "7 input types",
                    "6 teams",
                ],
            },
        ],
    }
    approved, phrasings = build_lookup_indexes(fake_registry)

    fixtures = [
        # (description, text, expected_violation_count)
        ("canonical phrasing passes",
         "SIEMs cover 21% of ATT&CK despite data for 90%.", 0),
        ("hallucinated 76% blocks",
         "SIEMs are missing 76% of ATT&CK coverage.", 1),
        ("UNVALIDATED inline opts out",
         "SIEMs are missing 76% of ATT&CK {{UNVALIDATED}}.", 0),
        ("skip marker opts out file",
         "stat-verify-skip\n\nSIEMs are missing 76% of ATT&CK.", 0),
        ("canonical handoff count passes",
         "42 handoffs across 6 teams.", 0),
        ("variant phrasing missing 79%",
         "missing 79% of ATT&CK coverage.", 0),
        ("code fence ignored",
         "```\nSIEMs are missing 76% of ATT&CK.\n```", 0),
        ("multiple violations in one string",
         "SIEMs miss 76% of ATT&CK and broke 99% of rules.", 2),
    ]

    failures = []
    for desc, text, expected in fixtures:
        # Apply skip marker check the same way lint_file does.
        if SKIP_MARKER in text:
            actual = 0
        else:
            actual = len(lint_text(text, approved, phrasings))
        status = "PASS" if actual == expected else "FAIL"
        print(f"  [{status}] {desc}: expected {expected}, got {actual}")
        if actual != expected:
            failures.append(desc)

    if failures:
        print(f"\nself-test: {len(failures)} FAILED", file=sys.stderr)
        sys.exit(1)
    print(f"\nself-test: all {len(fixtures)} fixtures passed")
    sys.exit(0)


def backtest_mode(target_dir: str) -> None:
    """Run verifier against every JSON file in target_dir tree. Report stats."""
    root = Path(target_dir)
    if not root.exists():
        print(f"stat-verify backtest: {target_dir} does not exist", file=sys.stderr)
        sys.exit(1)

    registry_path = find_registry(root)
    if registry_path is None:
        print("stat-verify backtest: no canonical/stat-registry.json found", file=sys.stderr)
        sys.exit(1)
    registry = load_registry(registry_path)

    total_files = 0
    in_scope_files = 0
    files_with_violations = 0
    total_violations = 0
    file_reports: list[dict] = []

    for path in root.rglob("*.json"):
        total_files += 1
        if not is_in_scope(str(path)):
            continue
        in_scope_files += 1
        violations = lint_file(path, registry)
        if violations:
            files_with_violations += 1
            total_violations += len(violations)
            file_reports.append({
                "file": str(path),
                "violations": violations,
            })

    print(f"stat-verify backtest:")
    print(f"  scanned:        {total_files} JSON files")
    print(f"  in-scope:       {in_scope_files}")
    print(f"  with blocks:    {files_with_violations}")
    print(f"  total claims:   {total_violations}")
    if file_reports:
        print(f"\n--- detail ---\n")
        for r in file_reports:
            print(f"\n{r['file']}")
            for v in r["violations"]:
                print(f"  • {v['token']} :: …{v['context'][:80]}…")
    sys.exit(0)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        hook_mode()
    elif sys.argv[1] == "--self-test":
        self_test()
    elif sys.argv[1] == "--backtest":
        if len(sys.argv) < 3:
            print("Usage: stat-verify.py --backtest <dir>", file=sys.stderr)
            sys.exit(1)
        backtest_mode(sys.argv[2])
    elif len(sys.argv) == 2:
        cli_mode(sys.argv[1])
    else:
        print("Usage: stat-verify.py [<file_path> | --self-test | --backtest <dir>]", file=sys.stderr)
        sys.exit(1)
