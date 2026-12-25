#!/usr/bin/env python3
"""
voice-substance-lint.py holds no style rule (ASK-6173). The founder ruled on
2026-12-24 that a style rule the system made up is deleted, code, setting,
prompt line and test, so this file stays callable only because settings files
and voice-stop-gate.py still run it; every file or hook path exits 0 and prints
nothing about style.

Usage:
    python3 voice-substance-lint.py <file_path>

Exit codes:
    0 = always, except a usage error
    1 = wrong number of arguments
"""

import json
import sys
from pathlib import Path


def hook_mode():
    """PostToolUse entrypoint: the rule is gone, so the hook is a no-op."""
    try:
        json.load(sys.stdin)
    except Exception:
        pass
    sys.exit(0)


def main():
    if len(sys.argv) != 2:
        sys.stderr.write("Usage: voice-substance-lint.py <file_path>\n")
        sys.exit(1)
    file_path = sys.argv[1]
    try:
        Path(file_path).read_text(encoding="utf-8")
    except Exception as e:
        sys.stderr.write(f"voice-substance-lint: read error: {e}\n")
        sys.exit(0)
    sys.exit(0)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        hook_mode()
    else:
        main()