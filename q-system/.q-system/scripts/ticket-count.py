#!/usr/bin/env python3
"""Open tickets per project, with held alerts left out and shown on their own line.

Founder 2026-12-21 (ASK-7845): a count should not include alert tickets that are
going to close anyway. A held alert (label triage:held) is one the nightly lane,
linear-alert-triage.py, judged not executable; it either re-enters on a recurrence
or closes once it has been quiet for QUIET_HOURS. So it is not open work.

A THIN READ ON PURPOSE. Open-ness, alert-ness and held-ness come from the lane's
own functions (fetch_open, is_alert_ticket, is_held), so this count cannot drift
from what the lane acts on. fetch_open is also where the "duplicate" state type
is left out: a second filter here would be a second answer to one question.

    python3 q-system/.q-system/scripts/ticket-count.py
"""
from __future__ import annotations

import importlib.util
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def count(issues: list, triage) -> tuple[Counter, int]:
    """(open tickets per project with held alerts left out, held alerts). Pure."""
    per, held = Counter(), 0
    for i in issues:
        if triage.is_alert_ticket(i.get("description") or "") and triage.is_held(i):
            held += 1
            continue
        per[(i.get("project") or {}).get("name") or "(no project)"] += 1
    return per, held


def render(per: Counter, held: int) -> str:
    rows = [f"{n:5d}  {p}" for p, n in sorted(per.items(), key=lambda kv: (-kv[1], kv[0]))]
    rows.append(f"{sum(per.values()):5d}  total open")
    rows.append(f"left out: {held} held alert(s) (they close when quiet "
                "or re-enter on a recurrence)")
    return "\n".join(rows)


def main() -> int:
    triage = _load("linear_alert_triage", "linear-alert-triage.py")
    ls = triage._load("linear_sync", "linear-sync.py")
    try:
        ls.linear_api_key()
    except Exception as exc:  # noqa: BLE001
        print(f"no Linear key configured ({exc})", file=sys.stderr)
        return 2
    print(render(*count(triage.fetch_open(ls, None), triage)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
