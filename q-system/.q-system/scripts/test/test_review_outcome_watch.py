#!/usr/bin/env python3
"""review-outcome-watch.py against real GitHub data (ASK-6627, Job 2 step 5).

The fixtures are captured `gh pr list` and `gh run list` output from
assafkip/kipi-system, 2026-11-26 to 2026-12-10 (126 merged PRs, 328 runs on main).
A stub `gh` serves them; KIPI_ALERT_CAPTURE keeps alert-to-linear.py off Linear;
KIPI_STATE_DIR keeps state off ~/.local/state/kipi. The real script runs.

Cases, picked from the real data:
- healthy: rollout merged 2026-12-03, read 2026-12-10. Before: 2 reverts, 0
  fix-forwards, 3 CI red on push. After: 0, 0, 2. Nothing filed.
- worse: merged 2026-12-04, read 2026-12-10T22. After carries the real
  "main red: ..." fix-forward (#1086), before has none. ONE line filed, naming
  the revert; a second run the same window files nothing more.
- one alert per window: worse (files), then a healthy run, then worse again files
  nothing more (PR #1089 review, major: a healthy run used to drop the marker).
Mutants: invert the comparison in worse_metrics (healthy case files); stop carrying
alerted_at into a healthy run (the third run files a second line).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "review-outcome-watch.py"
FX = HERE / "fixtures" / "review-outcome-watch"
MERGE_SHA = "d20fe864b7afa8714dd8d70af714303045f508e0"
FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("  ok: " if cond else "  FAIL: ") + msg)
    if not cond:
        FAILS.append(msg)


def make_gh(bin_dir: Path, merged_at: str, sha: str = MERGE_SHA) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    gh = bin_dir / "gh"
    merge_commit = '{"oid":"%s"}' % sha if sha else "null"
    gh.write_text(f"""#!/usr/bin/env bash
case "$1 $2" in
  "pr list") case "$*" in *--head*) printf '[{{"number":9999,"state":"MERGED"}}]\\n' ;; *) cat "{FX}/prs-merged.json" ;; esac ;;
  "pr view") printf '{{"mergedAt":"{merged_at}","mergeCommit":{merge_commit}}}\\n' ;;
  "run list") cat "{FX}/runs-main.json" ;;
  *) echo "stub gh: unexpected $*" >&2; exit 9 ;;
esac
""")
    gh.chmod(0o755)


def run(root: Path, merged_at: str, now: str, sha: str = MERGE_SHA) -> subprocess.CompletedProcess:
    make_gh(root / "bin", merged_at, sha)
    env = dict(os.environ, PATH=f"{root / 'bin'}:{os.environ['PATH']}",
               KIPI_STATE_DIR=str(root / "state"), KIPI_ALERT_CAPTURE=str(root / "alerts.txt"))
    return subprocess.run([sys.executable, str(SCRIPT), "--repo", "assafkip/kipi-system",
                           "--head", "sana/ask-6627-rollout", "--now", now], capture_output=True, text=True, env=env)


def alerts(root: Path) -> list[str]:
    p = root / "alerts.txt"
    return p.read_text().splitlines() if p.exists() else []


def state(root: Path) -> dict:
    return json.loads((root / "state" / "review-outcome-watch.json").read_text())


def case_healthy(root: Path) -> None:
    out = run(root, "2026-12-03T00:00:00Z", "2026-12-10T00:00:00Z")
    check(out.returncode == 0, f"healthy run exits 0 (got {out.returncode}: {out.stderr[-300:]})")
    s = state(root)
    check(s["status"] == "healthy", f"healthy window reads healthy (got {s['status']}, {s.get('worse')})")
    check(s["before"] == {"reverts": 2, "fix_forwards": 0, "ci_red": 3}, f"before counts {s['before']}")
    check(alerts(root) == [], "a healthy day files nothing")


def case_worse(root: Path) -> None:
    out = run(root, "2026-12-04T00:00:00Z", "2026-12-10T22:00:00Z")
    check(out.returncode == 0, f"worse run exits 0 (got {out.returncode}: {out.stderr[-300:]})")
    s = state(root)
    check(s["status"] == "worse" and "fix_forwards" in s["worse"], f"worse window reads worse ({s.get('worse')})")
    lines = alerts(root)
    check(len(lines) == 1, f"one alert line filed (got {len(lines)})")
    check(bool(lines) and f"git revert {MERGE_SHA[:12]}" in lines[0], "the alert names the revert")
    run(root, "2026-12-04T00:00:00Z", "2026-12-10T22:30:00Z")
    check(len(alerts(root)) == 1, "a second worse run in the same window files nothing more")
    hist = (root / "state" / "review-outcome-watch.jsonl").read_text().splitlines()
    check(len(hist) == 2, f"each run appends one history line (got {len(hist)})")


def case_one_alert_across_a_healthy_run(root: Path) -> None:
    run(root, "2026-12-04T00:00:00Z", "2026-12-10T22:00:00Z")   # worse: files
    run(root, "2026-12-04T00:00:00Z", "2026-12-06T00:00:00Z")   # healthy in between
    check(state(root)["status"] == "healthy" and bool(state(root).get("alerted_at")),
          "a healthy run keeps the window's alert marker")
    run(root, "2026-12-04T00:00:00Z", "2026-12-10T23:00:00Z")   # worse again
    check(len(alerts(root)) == 1, f"one alert across worse, healthy, worse (got {len(alerts(root))})")


def case_null_merge_commit_still_dedups(root: Path) -> None:
    # gh can answer mergeCommit null (PR #1089 round 2, minor): the window is still one alert.
    for now in ("2026-12-10T21:00:00Z", "2026-12-10T22:00:00Z", "2026-12-10T23:00:00Z"):
        run(root, "2026-12-04T00:00:00Z", now, sha="")
    lines = alerts(root)
    check(len(lines) == 1, f"null mergeCommit: one alert across three worse runs (got {len(lines)})")
    check(bool(lines) and "merge commit of PR #9999" in lines[0], "with no sha the alert names the PR to revert")


def case_pending_and_closed(root: Path) -> None:
    out = run(root, "", "2026-12-10T00:00:00Z")
    check(out.returncode == 0 and state(root)["status"] == "pending", "an unmerged PR reads pending")
    out = run(root, "2026-12-01T00:00:00Z", "2026-12-10T00:00:00Z")
    check(out.returncode == 0 and "window closed" in out.stdout, "past the window it says closed")
    check(alerts(root) == [], "pending and closed file nothing")


def main() -> int:
    print("test_review_outcome_watch.py")
    for case in (case_healthy, case_worse, case_one_alert_across_a_healthy_run,
                 case_null_merge_commit_still_dedups, case_pending_and_closed):
        with tempfile.TemporaryDirectory() as tmp:
            case(Path(tmp))
    print(f"\n{'FAIL' if FAILS else 'PASS'}: {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
