"""For each timed-out run: did the log show a PR number or a WIP commit for that issue within 15 min after?"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

LOG = (Path.home() / ".config/kipi/linear-worker.log").read_text(errors="replace").splitlines()
d = json.load(open(sys.argv[1]))
tsre = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (ASK-\d+)[: ](.*)$")
idx = []
for line in LOG:
    m = tsre.match(line)
    if m:
        idx.append((dt.datetime.fromisoformat(m.group(1).replace("Z", "+00:00")), m.group(2), m.group(3)))
pr = wip = either = 0
for o in d:
    t = dt.datetime.fromisoformat(o["ts"].replace("Z", "+00:00"))
    after = [x[2] for x in idx if x[1] == o["issue"] and t <= x[0] <= t + dt.timedelta(minutes=15)]
    has_pr = any(re.search(r"PR #\d+", s) for s in after)
    has_wip = "WIP committed" in o["outcome"]
    pr += has_pr
    wip += has_wip
    either += has_pr or has_wip
print(f"timeouts {len(d)}: PR seen after {pr}, WIP committed {wip}, commit or PR {either}")
