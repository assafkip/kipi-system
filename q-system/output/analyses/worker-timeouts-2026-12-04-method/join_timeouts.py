"""Join timed-out run-duration lines to run-tokens rows (ticket + time) and find transcripts.

Read-only over the live log and ledger; prints counts and ids, never transcript content.
"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

LOG = Path.home() / ".config/kipi/linear-worker.log"
TOK = Path.home() / ".local/state/kipi/run-tokens.jsonl"
PROJ = Path.home() / ".claude/projects"

pat = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) run-duration (\S+) secs=(\S+) limit=\S+ edits_last_10m=(\S+) (?:session=(\S+) )?outcome=(.*)$")
runs = sorted({m.groups() for line in LOG.read_text(errors="replace").splitlines() if (m := pat.match(line))})
print("distinct run-duration lines:", len(runs))
to = [r for r in runs if r[2].isdigit() and int(r[2]) >= 1795]
print("timed out (secs>=1795):", len(to))

rows = [json.loads(l) for l in TOK.read_text().splitlines() if l.strip()]
def ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))

out = []
for r in to:
    t = ts(r[0])
    best = None
    # A line written after ASK-6415 names its session; use it. Older lines are
    # joined by ticket and time. The row used to precede the line; after
    # ASK-6415 it follows it (written at step 5), so the window is both ways
    # (PR #993 review round 1: a one-way window joined 0 new runs).
    if r[4] and r[4] != "none":
        best = (0, r[4])
    for row in rows:
        if row.get("ticket") != r[1]:
            continue
        d = (t - ts(row["ts"])).total_seconds()
        if -900 <= d <= 600 and (best is None or abs(d) < best[0]):
            best = (abs(d), row["session"])
    sid = best[1] if best else None
    hits = sorted(PROJ.glob(f"*/{sid}.jsonl")) if sid else []
    out.append({"ts": r[0], "issue": r[1], "secs": int(r[2]), "edits10": r[3], "outcome": r[5],
                "session": sid, "transcript": str(hits[0]) if hits else None})
print("joined to a session:", sum(1 for o in out if o["session"]))
print("transcript found:", sum(1 for o in out if o["transcript"]))
json.dump(out, open(sys.argv[1], "w"), indent=1)
