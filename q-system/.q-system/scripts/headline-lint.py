#!/usr/bin/env python3
"""
headline-lint.py — Deterministic em dash check for titles.

Pairs with the headline-engineering skill. The founder's only title rule is
no em dash (ASK-6173); the title shapes, hedge words, gratitude tells, length
ranges, sweet spot, and first-seven-words checks were made up and are deleted.

Usage:
    python3 headline-lint.py <file_path>

Exit codes:
    0 = clean or out of scope
    2 = the H1 title contains an em dash, or the file could not be read
    1 = wrong number of arguments

Override:
    Add <!-- headline-lint-skip --> anywhere in the file to bypass.

Scope:
    Fires when:
      - File path matches q-system/output/articles/*.md or q-system/marketing/*.md
      - Or file frontmatter contains platform: x|twitter|reddit|linkedin|medium|substack
      - Or file frontmatter contains kind: post|article
"""

import json
import re
import sys
from pathlib import Path

SKIP_MARKER = "headline-lint-skip"

HEADLINE_PATH_PATTERNS = [
    r"q-system/output/articles/.*\.md$",
    r"q-system/marketing/.*\.md$",
    r"q-system/output/linkedin-.*\.md$",
    r"q-system/output/medium-.*\.md$",
    r"q-system/output/substack-.*\.md$",
    r"q-system/output/.*-post-.*\.md$",
]

HEADLINE_PLATFORMS = frozenset({
    "x", "twitter", "reddit", "linkedin", "medium", "substack",
})

EMDASH_RE = re.compile(r"—")

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
H1_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)


def parse_frontmatter(text):
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    raw = match.group(1)
    fields = {}
    for line in raw.splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            fields[key.strip().lower()] = value.strip().strip('"').strip("'").lower()
    body = text[match.end():]
    return fields, body


def is_headline_path(file_path):
    path_str = str(file_path)
    for pattern in HEADLINE_PATH_PATTERNS:
        if re.search(pattern, path_str):
            return True
    return False


def should_lint(file_path, text):
    fields, _ = parse_frontmatter(text)
    if is_headline_path(file_path):
        return True, fields
    if fields.get("platform") in HEADLINE_PLATFORMS:
        return True, fields
    if fields.get("kind") in {"post", "article"}:
        return True, fields
    return False, {}


def extract_h1(body):
    """Return (title, line_number) for the first H1, or (None, 0)."""
    for i, line in enumerate(body.splitlines(), start=1):
        match = H1_RE.match(line)
        if match:
            return match.group(1).strip(), i
    return None, 0


def check_emdash_title(title):
    if EMDASH_RE.search(title):
        return [{"rule": "title-emdash", "detail": "em dash in title (use comma, period, or hyphen instead)"}]
    return []


def lint_file(file_path):
    text = Path(file_path).read_text(encoding="utf-8")

    if SKIP_MARKER in text:
        return []

    in_scope, _ = should_lint(file_path, text)
    if not in_scope:
        return []

    _, body = parse_frontmatter(text)
    if not body:
        body = text

    title, line_no = extract_h1(body)
    if not title:
        return []

    violations = []
    for v in check_emdash_title(title):
        v["line"] = line_no
        violations.append(v)
    return violations


def format_report(file_path, violations):
    if not violations:
        return ""
    lines = [f"headline-lint: {len(violations)} violation(s) in {file_path}:"]
    for v in violations:
        line_str = f"line {v.get('line', 0)} " if v.get("line") else ""
        lines.append(f"  {line_str}[{v['rule']}] {v['detail']}")
    lines.append("")
    lines.append("Fix the title in place, or add <!-- headline-lint-skip --> to bypass.")
    return "\n".join(lines)


def hook_mode():
    try:
        payload = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    tool_name = payload.get("tool_name", "")
    if tool_name not in ("Edit", "Write", "MultiEdit"):
        sys.exit(0)

    file_path = payload.get("tool_input", {}).get("file_path", "")
    if not file_path:
        sys.exit(0)

    # Self-scope: only headline-bearing content paths. Fast-exit on code/non-content
    # without reading the file (token discipline: deploy only when needed).
    if not is_headline_path(file_path):
        sys.exit(0)

    try:
        violations = lint_file(file_path)
    except Exception as e:
        print(f"headline-lint: read error: {e}", file=sys.stderr)
        sys.exit(2)

    if violations:
        print(format_report(file_path, violations), file=sys.stderr)
        sys.exit(2)
    sys.exit(0)


def cli_mode(file_path):
    try:
        violations = lint_file(file_path)
    except Exception as e:
        print(f"headline-lint: read error: {e}", file=sys.stderr)
        sys.exit(2)

    if violations:
        print(format_report(file_path, violations))
        sys.exit(2)
    print(f"headline-lint: clean ({file_path})")
    sys.exit(0)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        hook_mode()
    elif len(sys.argv) == 2:
        cli_mode(sys.argv[1])
    else:
        print("Usage: headline-lint.py <file_path>", file=sys.stderr)
        sys.exit(1)