#!/usr/bin/env python3
"""How long a green pull request waits for its verdict, and who read it (ASK-7973).

    review-wait.py [--repo owner/name] [--last 20] [--prs 1508,1699 | --open] [--reviews DIR] [--json]

For each of the last merged pull requests that a reader read, per pushed commit:
  green     the moment the required test checks (validate, verify) had all passed
  verdict   the first final kipi/reviewer-approved status on that commit. A high-risk change has
            two readers; its status is `pending` until the second one has answered, so this moment
            is the end of BOTH reads.
  wait      verdict minus green, in minutes; 0 when the verdict came first
"all" adds the waits of every commit of the pull request, and counts a green commit that never got a
verdict until the next push took its place. THE GOAL (under 15 minutes) is the median of "all": the
last commit alone hides the rounds before it (10 against 18 on 2026-12-24).
"slot" is the part of "all" in which no reader was reading, "read" the part in which one was.
"last" is the wait on the last commit a reader read.

The names of the readers, their minutes and the reads that ended without a verdict come from the
review files on this machine. A seat with no credits ends in seconds and hands the read to the
next one; it is not a reader and is not counted.

An approval carried over a push, the light lane and the reviewer floor are not a read. A pull
request with none is listed under "no reader" and stays out of the median: an instant approval
would make the line look short.

--open measures the open ones instead, up to now. The merged ones alone flatter the line: a change
that waits for its verdict is not among them.

Exit 0: measured. Exit 1: GitHub did not answer, so there is no number. It writes nothing.
"""
import argparse
import json
import re
import statistics
import subprocess
import sys
from datetime import datetime
from pathlib import Path

GOAL = 15   # minutes, and no read without a verdict (founder's order of 2026-12-24)
NEEDED = ("validate", "verify")
CONTEXT = "kipi/reviewer-approved"
NOT_A_READ = re.compile(r"^(no reviewer verdict|carried|light lane)")
# <owner>_<repo>__pr-<n>-<start, local time>.md, with .no-verdict when the read gave none
FILE = re.compile(r"__pr-(\d+)-(\d{8}-\d{6})\.md(\.no-verdict)?$")
KIMI = re.compile(r"bedrock_review: (\S+) ran ")
LONGEST = 45 * 60   # a read is cut at 40 minutes, and asked for its verdict for 5 more
CODEX = "Reading additional input from stdin"   # line 1 of what `codex exec` prints


def gh(path, pages=False):
    cmd = ["gh", "api", path] + (["--paginate", "--slurp"] if pages else [])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise RuntimeError(f"gh api {path.split('?')[0]}: {r.stderr.strip()[:200]}")
    return json.loads(r.stdout)


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def green_at(checks):
    """The first moment every needed check had a pass, or None. PURE."""
    first = {}
    for c in checks:
        if c["name"] in NEEDED and c["conclusion"] == "success":
            t = ts(c["completed_at"])
            first[c["name"]] = min(t, first.get(c["name"], t))
    return max(first.values()) if len(first) == len(NEEDED) else None


def verdict_at(statuses):
    """(time, word) of the first final verdict a reader gave, or (None, None). PURE."""
    rows = sorted((ts(s["created_at"]), s["state"]) for s in statuses
                  if s["context"] == CONTEXT and s["state"] in ("success", "failure")
                  and not NOT_A_READ.match(s["description"] or ""))
    return rows[0] if rows else (None, None)


def split(begin, end, reads):
    """Where the minutes between begin and end went: before a read, during one, between or after
    reads, or no read at all. The four add up to the whole. PURE."""
    if end <= begin:
        return {}
    spans = sorted((max(begin, r["start"]), min(end, r["end"])) for r in reads
                   if r["start"] < end and r["end"] > begin)
    if not spans:
        # A read that ended before the tests did left the change waiting for something else.
        return {"between reads" if any(r["end"] <= begin for r in reads) else "never read": end - begin}
    out, at = {"before a read": spans[0][0] - begin, "reading": 0.0, "between reads": 0.0}, spans[0][0]
    for a, b in spans:
        out["between reads"] += max(0.0, a - at)
        out["reading"] += max(0.0, b - max(a, at))
        at = max(at, b)
    out["between reads"] += end - at
    return out


def waits(heads, ended):
    """What each green commit waited. `heads` in push order, `ended` the merge. PURE."""
    out = []
    for i, h in enumerate(heads):
        if h["green"] is None or (h["verdict"] is None and h["unread"]):
            continue
        until = h["verdict"]
        if until is None:
            until = heads[i + 1]["pushed"] if i + 1 < len(heads) else ended
        out.append({"sha": h["sha"][:9], "wait": max(0.0, until - h["green"]) / 60,
                    "went": split(h["green"], until, h["reads"]), "verdict": h["word"] or "none"})
    return out


def reader_of(path):
    """Who wrote this review, from its first line. Opus prints its review alone, so a file that
    is neither Kimi's nor Codex's is his; an empty one is his too, the others write at the start."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        line = fh.readline()
    m = KIMI.match(line)
    if m:
        return "kimi" if "kimi" in m.group(1) else m.group(1)
    return "codex" if line.startswith(CODEX) else "opus"


def reads(folder, slug, pr):
    """Every read of this pull request on this machine, oldest first."""
    out = []
    for d, seat in ((Path(folder), "first"), (Path(folder) / "codex", "second")):
        for p in d.glob(f"{slug.replace('/', '_')}__pr-{pr}-*"):
            m = FILE.search(p.name)
            if not m:
                continue
            st = p.stat()
            begun = datetime.strptime(m.group(2), "%Y%m%d-%H%M%S").timestamp()
            # An empty file was made at the start, so only its renaming dates the end. When the read
            # itself was killed a later one renames it: "232 minutes" on PR 1508. Hence the bound.
            end = st.st_mtime if st.st_size else min(st.st_ctime, begun + LONGEST)
            out.append({"start": begun, "end": end, "who": reader_of(p), "seat": seat,
                        "verdict": not m.group(3) and st.st_size > 0})
    return sorted(out, key=lambda r: r["start"])


def measure(repo, pr, folder):
    n = pr["number"]
    shas = [c["sha"] for page in gh(f"repos/{repo}/pulls/{n}/commits?per_page=100", True) for c in page]
    mine, heads = reads(folder, repo, n), []
    for sha in shas:
        checks = [c for page in gh(f"repos/{repo}/commits/{sha}/check-runs?per_page=100&filter=all", True)
                  for c in page["check_runs"]]
        if not checks:
            continue   # it was never the head of a push
        rows = [s for page in gh(f"repos/{repo}/commits/{sha}/statuses?per_page=100", True) for s in page]
        at, word = verdict_at(rows)
        heads.append({"sha": sha, "green": green_at(checks), "verdict": at, "word": word,
                      "pushed": min(ts(c["started_at"]) for c in checks),
                      "unread": any(s["context"] == CONTEXT and s["state"] == "success"
                                    and NOT_A_READ.match(s["description"] or "") for s in rows)})
    ended = ts(pr["merged_at"]) if pr["merged_at"] else datetime.now().timestamp()
    for i, h in enumerate(heads):
        until = heads[i + 1]["pushed"] if i + 1 < len(heads) else ended
        h["reads"] = [r for r in mine if h["pushed"] - 60 <= r["start"] < until]
    w = waits(heads, ended)
    read = [x for x in w if x["verdict"] != "none"]
    return {"pr": n, "title": pr["title"], "heads": w, "last": read[-1] if read else None,
            "all": sum(x["wait"] for x in w), "reads": mine}


def merged(repo):
    """Merged pull requests, newest first, from the 300 that changed last."""
    # By number: a pull request that changes between two pages is on both, and would count twice.
    rows = {r["number"]: r for p in (1, 2, 3)
            for r in gh(f"repos/{repo}/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100&page={p}")}
    return sorted((r for r in rows.values() if r["merged_at"]), key=lambda r: r["merged_at"], reverse=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default="assafkip/kipi-system")
    ap.add_argument("--last", type=int, default=20)
    ap.add_argument("--prs", help="these numbers instead of the last merged ones")
    ap.add_argument("--open", action="store_true", help="every open one that is not a draft, up to now")
    ap.add_argument("--reviews", default=str(Path.home() / ".config/kipi/pr-reviews"))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    got, none = [], []
    try:
        if a.prs:
            todo = [gh(f"repos/{a.repo}/pulls/{n}") for n in a.prs.split(",")]
        elif a.open:
            todo = [r for page in gh(f"repos/{a.repo}/pulls?state=open&base=main&per_page=100", True)
                    for r in page if not r["draft"]]
        else:
            todo = merged(a.repo)
        for pr in todo:
            m = measure(a.repo, pr, a.reviews)
            (got if m["last"] or ((a.prs or a.open) and m["heads"]) else none).append(m)
            if len(got) == a.last and not (a.prs or a.open):
                break
    except (RuntimeError, subprocess.SubprocessError, OSError, ValueError, KeyError) as e:
        print(f"review-wait: no number, GitHub did not answer: {e}", file=sys.stderr)
        return 1
    every = [r for m in got for r in m["reads"]]
    cut = [r for r in every if not r["verdict"]]
    lasts = [m["last"]["wait"] for m in got if m["last"]]
    went = {}
    for m in got:
        for h in m["heads"]:
            for k, v in h["went"].items():
                went[k] = went.get(k, 0) + v / 60
        m["read"] = sum(h["went"].get("reading", 0) for h in m["heads"]) / 60
        m["slot"] = m["all"] - m["read"]
    out = {"prs": len(lasts), "goal_met": bool(got) and statistics.median(m["all"] for m in got) < GOAL and not cut,
           "median_slot": statistics.median(m["slot"] for m in got) if got else None,
           "median_read": statistics.median(m["read"] for m in got) if got else None,
           "went": {k: round(v) for k, v in went.items()}, "median_last": statistics.median(lasts) if lasts else None,
           "median_all": statistics.median(m["all"] for m in got) if got else None,
           "reads": len(every), "reads_without_verdict": len(cut),
           "minutes_without_verdict": round(sum(r["end"] - r["start"] for r in cut) / 60),
           "no_reader": [m["pr"] for m in none]}
    if a.json:
        print(json.dumps({**out, "rows": got}, indent=1))
        return 0
    print("PR      all  slot  read  last  read by (minutes)")
    for m in got:
        who = ", ".join(f"{r['who']}{' 2nd' if r['seat'] == 'second' else ''} {(r['end'] - r['start']) / 60:.0f}"
                        + ("" if r["verdict"] else " NO VERDICT") for r in m["reads"])
        last = m["last"]["wait"] if m["last"] else None
        cell = "".join("     ?" if v is None else f"{v:6.0f}" for v in (m["all"], m["slot"], m["read"], last))
        print(f"{m['pr']:<5}{cell}  {who or 'no review file here'}")
    if lasts:
        print(f"\nmedian minutes from tests green to the verdict, all commits of a change: {out['median_all']:.0f}"
              f" ({len(lasts)} changes). No reader reading {out['median_slot']:.0f}, reading {out['median_read']:.0f};"
              f" the last commit alone {out['median_last']:.0f}")
    print(f"reads that ended without a verdict: {len(cut)} of {len(every)}, {out['minutes_without_verdict']} minutes")
    print("where the minutes of all commits went:",
          ", ".join(f"{k} {v}" for k, v in sorted(out["went"].items(), key=lambda x: -x[1])) or "nowhere")
    print(f"goal (under {GOAL} minutes, no read without a verdict):", "MET" if out["goal_met"] else "NOT MET")
    print("no reader (carried, light lane, never green):",
          ", ".join(map(str, out["no_reader"])) or "none")
    return 0


if __name__ == "__main__":
    sys.exit(main())
