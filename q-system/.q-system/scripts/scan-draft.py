#!/usr/bin/env python3
"""
Deterministic anti-AI scanner for bus files.
Greps JSON copy fields for his banned phrases and for em dashes.

Usage:
    python3 scan-draft.py <bus-file.json>
    python3 scan-draft.py <bus-file.json> --json

Exit 0 = pass (no violations)
Exit 1 = fail (violations found)
"""

import json
import re
import sys
import os

# His phrases and nothing else (founder ruling 2026-12-24, ASK-6173: a style rule the system
# made up is deleted). The word list, the stock phrases and the hedge count are gone.
BANNED_PHRASES = ["circling back", "just checking in", "following up on my last", "the real unlock"]

EMDASH = "\u2014"

# --- Compile patterns ---

PHRASE_PATTERNS = [re.compile(r"\b" + re.escape(p), re.IGNORECASE) for p in BANNED_PHRASES]


def extract_text_fields(data, prefix=""):
    """Recursively extract all string fields that look like copy."""
    texts = []
    if isinstance(data, dict):
        for key, val in data.items():
            path = f"{prefix}.{key}" if prefix else key
            if isinstance(val, str) and key in (
                "copy", "linkedin_draft", "x_thread", "rewritten_copy",
                "full_post_text", "dm_text", "cr_text", "comment_text",
                "email_body", "subject", "body", "text", "draft",
            ):
                texts.append((path, val))
            elif isinstance(val, (dict, list)):
                texts.extend(extract_text_fields(val, path))
    elif isinstance(data, list):
        for i, item in enumerate(data):
            texts.extend(extract_text_fields(item, f"{prefix}[{i}]"))
    return texts


def scan_text(field_path, text):
    """Scan a single text field. Return list of violations."""
    violations = []

    for pattern in PHRASE_PATTERNS:
        for match in pattern.finditer(text):
            start = max(0, match.start() - 20)
            end = min(len(text), match.end() + 20)
            violations.append({
                "type": "banned_phrase",
                "word": match.group(),
                "field": field_path,
                "context": text[start:end].replace("\n", " "),
            })

    emdash_count = text.count(EMDASH)
    if emdash_count > 0:
        violations.append({
            "type": "emdash",
            "word": "emdash",
            "field": field_path,
            "context": f"{emdash_count} emdash(es) found",
        })

    return violations


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 scan-draft.py <bus-file.json> [--json]", file=sys.stderr)
        sys.exit(2)

    filepath = sys.argv[1]
    json_output = "--json" in sys.argv

    if not os.path.exists(filepath):
        print(f"File not found: {filepath}", file=sys.stderr)
        sys.exit(2)

    with open(filepath) as f:
        data = json.load(f)

    text_fields = extract_text_fields(data)

    all_violations = []
    all_text = ""

    for field_path, text in text_fields:
        all_text += " " + text
        violations = scan_text(field_path, text)
        all_violations.extend(violations)

    passed = len(all_violations) == 0
    word_count = len(all_text.split())

    result = {
        "pass": passed,
        "file": os.path.basename(filepath),
        "fields_scanned": len(text_fields),
        "words_scanned": word_count,
        "violation_count": len(all_violations),
        "violations": all_violations,
    }

    if json_output:
        print(json.dumps(result, indent=2))
    else:
        if passed:
            print(f"PASS  {os.path.basename(filepath)}  ({word_count} words, {len(text_fields)} fields)")
        else:
            print(f"FAIL  {os.path.basename(filepath)}  ({len(all_violations)} violations)")
            for v in all_violations:
                print(f"  [{v['type']}] \"{v['word']}\" in {v['field']}")
                print(f"    ...{v['context']}...")

    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
