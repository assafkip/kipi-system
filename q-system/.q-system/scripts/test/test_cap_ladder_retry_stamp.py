#!/usr/bin/env python3
"""cap-ladder.py: a rung 1-3 retry return records its handled state (ASK-5849).

The cases live in test_cap_ladder.py (case_retry_stamp, with its fixture world).
They run from this file, under their own capability-manifest entry, because
test_cap_ladder.py already sits near its own runtime bound (PR #910 round 1).

Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    spec = importlib.util.spec_from_file_location("test_cap_ladder_cases", str(HERE / "test_cap_ladder.py"))
    cases = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cases)
    print("test_cap_ladder_retry_stamp.py")
    if not cases.LADDER.exists():
        print(f"FAIL: no {cases.LADDER}")
        return 1
    cases.case_retry_stamp()
    cases.case_no_pr_goes_on()
    print(f"\n{'FAIL' if cases.FAILS else 'PASS'}: {len(cases.FAILS)} failed")
    return 1 if cases.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
