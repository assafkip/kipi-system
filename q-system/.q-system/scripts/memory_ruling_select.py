#!/usr/bin/env python3
"""memory_ruling_select: the fixed set of memory notes that carry a founder ruling (ASK-7149).

Founder, 2026-12-15: "Memory notes are useless. They should be enforced in code."
memory_triage.py sorts every rule note into a class. This picks, from that
sidecar, the notes whose text carries a founder ruling, so "every founder ruling
left ACTIVE-UNENFORCED" is one command with one number, not a grep someone
retypes. PR #1228's report said 261 and a looser grep said 210: two hand-typed
selectors gave two answers, which is why the selector is code.

The set is chosen by the note's TEXT, never by its class, so a note that moves
to HELD or SUPERSEDED stays in the set and the before/after counts compare the
same notes. Editing the ruling words out of a note would drop it from the set;
--check therefore also refuses when a note listed in a pinned checklist is
missing from the set (the checklist is the denominator, not the live grep).

Read-only. Writes nothing but stdout (and --out when asked).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

# Each alternative is a founder-ruling marker measured on the 2026-12-16 sidecar.
# "founder" alone was rejected: 611 notes, most naming him as a subject, not a ruling.
RULING_RE = re.compile(
    r"verbatim|\bFounder,? 20\d\d|\bruling\b|\bruled\b|USER-DIRECTED|founder-directed|"
    r"[Ff]ounder[- ](?:said|says|ruled|directed|wrote|asked|told)")


def sidecar_path() -> Path:
    env = os.environ.get("KIPI_MEMORY_TRIAGE")
    return Path(env) if env else Path.home() / ".local/state/kipi/memory-triage.json"


def tilde(p: str) -> str:
    home = str(Path.home())
    return "~" + p[len(home):] if p.startswith(home + os.sep) else p


def ruling_line(text: str) -> str:
    """The first line carrying the marker, trimmed: what the checklist shows."""
    for line in text.splitlines():
        if RULING_RE.search(line):
            return line.strip()[:300]
    return ""


def select(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        try:
            text = Path(r["note"]).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if RULING_RE.search(text):
            out.append({"note": tilde(r["note"]), "class": r["class"], "sha256": r.get("sha256", ""),
                        "ruling": ruling_line(text)})
    return out


def load_pinned(path: Path) -> set[str]:
    """A JSON array or jsonl of rows with a "note" key. Both: a repo that ignores
    *.jsonl (consulting does) keeps its checklist as an array, one row per line."""
    text = path.read_text(encoding="utf-8")
    try:
        rows = json.loads(text)
    except ValueError:
        rows = [json.loads(l) for l in text.splitlines() if l.strip()]
    return {r["note"] for r in rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sidecar", help="triage sidecar (default: KIPI_MEMORY_TRIAGE or ~/.local/state/kipi/memory-triage.json)")
    ap.add_argument("--pinned", help="checklist jsonl whose notes are the denominator")
    ap.add_argument("--out", help="write the selected rows as jsonl")
    ap.add_argument("--check", action="store_true",
                    help="exit 1 while any selected note is ACTIVE-UNENFORCED or a pinned note fell out")
    a = ap.parse_args(argv)
    data = json.loads(Path(a.sidecar or sidecar_path()).read_text(encoding="utf-8"))
    sel = select(data.get("notes", []))
    counts: dict = {}
    for r in sel:
        counts[r["class"]] = counts.get(r["class"], 0) + 1
    if a.out:
        Path(a.out).write_text("".join(json.dumps(r) + "\n" for r in sel), encoding="utf-8")
    active = [r for r in sel if r["class"] == "ACTIVE-UNENFORCED"]
    print(f"founder-ruling notes: {len(sel)} ({', '.join(f'{k} {v}' for k, v in sorted(counts.items()))}); "
          f"sidecar generated {data.get('generated', '?')}")
    missing: list[str] = []
    if a.pinned:
        live = {r["note"] for r in sel}
        # A pinned note that the triage no longer lists as a rule note (it stopped
        # stating a rule) is not missing. One whose ruling words were cut is, and
        # so is one that was deleted: a note never leaves the backlog by vanishing.
        listed = {tilde(r["note"]) for r in data.get("notes", [])}
        for n in sorted(load_pinned(Path(a.pinned)) - live):
            if not Path(os.path.expanduser(n)).is_file():
                missing.append(n)
                print(f"  pinned note was deleted: {n}")
            elif n in listed:
                missing.append(n)
                print(f"  pinned note lost its ruling marker: {n}")
    if a.check:
        for r in active:
            print(f"  ACTIVE-UNENFORCED {r['note']}")
        return 1 if active or missing else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
