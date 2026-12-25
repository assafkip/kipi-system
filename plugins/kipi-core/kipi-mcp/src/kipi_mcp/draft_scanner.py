from __future__ import annotations

import re


class DraftScanner:

    # His phrases and nothing else (founder ruling 2026-12-24, ASK-6173: a style rule the system
    # made up is deleted). The word list, the stock phrases and the hedge count are gone.
    BANNED_PHRASES = ["circling back", "just checking in", "following up on my last", "the real unlock"]

    EMDASH = "\u2014"

    COPY_FIELD_NAMES = {
        "copy", "linkedin_draft", "x_thread", "rewritten_copy",
        "full_post_text", "dm_text", "cr_text", "comment_text",
        "email_body", "subject", "body", "text", "draft",
    }

    _phrase_patterns = [
        re.compile(r"\b" + re.escape(p), re.IGNORECASE) for p in BANNED_PHRASES
    ]

    def scan(self, data: dict) -> dict:
        text_fields = self._extract_text_fields(data)
        all_violations: list[dict] = []
        all_text = ""

        for field_path, text in text_fields:
            all_text += " " + text
            all_violations.extend(self._scan_text(field_path, text))

        word_count = len(all_text.split())

        return {
            "pass": len(all_violations) == 0,
            "file": "",
            "fields_scanned": len(text_fields),
            "words_scanned": word_count,
            "violation_count": len(all_violations),
            "violations": all_violations,
        }

    def _extract_text_fields(self, data, prefix: str = "") -> list[tuple[str, str]]:
        texts: list[tuple[str, str]] = []
        if isinstance(data, dict):
            for key, val in data.items():
                path = f"{prefix}.{key}" if prefix else key
                if isinstance(val, str) and key in self.COPY_FIELD_NAMES:
                    texts.append((path, val))
                elif isinstance(val, (dict, list)):
                    texts.extend(self._extract_text_fields(val, path))
        elif isinstance(data, list):
            for i, item in enumerate(data):
                texts.extend(self._extract_text_fields(item, f"{prefix}[{i}]"))
        return texts

    def _scan_text(self, field_path: str, text: str) -> list[dict]:
        violations: list[dict] = []

        for pattern in self._phrase_patterns:
            for match in pattern.finditer(text):
                start = max(0, match.start() - 20)
                end = min(len(text), match.end() + 20)
                violations.append({
                    "type": "banned_phrase",
                    "word": match.group(),
                    "field": field_path,
                    "context": text[start:end].replace("\n", " "),
                })

        emdash_count = text.count(self.EMDASH)
        if emdash_count > 0:
            violations.append({
                "type": "emdash",
                "word": "emdash",
                "field": field_path,
                "context": f"{emdash_count} emdash(es) found",
            })

        return violations
