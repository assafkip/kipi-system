import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import classify  # noqa: E402

d = json.load(open(sys.argv[1]))
rows = json.load(open(sys.argv[2]))
print("classes", collections.Counter(r["class"] for r in rows))
print("waiting detail", [r["detail"] for r in rows if r["class"] == "waiting"])
print("idle at kill (turn ended)", [r["idle_at_kill_min"] for r in rows if r["idle_at_kill_min"] is not None])
pe = [r for r in rows if r["class"] == "producing"]
print("producing with edits in window", sum(1 for r in pe if r["window_edits_ok"] > 0), "without", sum(1 for r in pe if r["window_edits_ok"] == 0))
print("outcome x class", collections.Counter((r["class"], r["outcome"].split(",")[1].strip()[:20]) for r in rows))
print("edits10 log>0 by class", collections.Counter((r["class"], r["edits10_log"] not in ("0", "?")) for r in rows))
# whole-run denial totals, main + subagents
tot = collections.Counter()
runs_with_hook = 0
retry = 0
for o in d:
    main = Path(o["transcript"])
    files = [main] + sorted((main.with_suffix("") / "subagents").glob("*.jsonl"))
    k = collections.Counter()
    for f in files:
        u, r, _ = classify.load(f)
        k.update(x[1] for x in r.values())
        for line in f.read_text(errors="replace").splitlines():
            if "identical" in line and "PreToolUse" in line:
                retry += 1
    tot.update(k)
    runs_with_hook += k["hook"] > 0
print("whole-run results", dict(tot), "runs with >=1 hook denial", runs_with_hook)
print("lines mentioning identical+PreToolUse", retry)
