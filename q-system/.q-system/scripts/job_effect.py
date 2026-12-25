#!/usr/bin/env python3
"""job_effect.py -- what a scheduled job PLANNED next to what it DID (ASK-7791).

WHY THIS EXISTS. com.kipi.worktree-reaper ran every 2 hours, exited 0 and logged
`removed=0 kept=125` while free disk fell from 22.3 GB to 5.1 GB: 12 of 13 planned
salvages failed and were filed as "kept" (rca-worktree-reaper-silent-noop-2026-12-21.md).
launchd-health and fleet-health read exit codes only, so a job that runs and does
nothing reads healthy forever. Founder, 2026-12-21: the reaper lesson applies to every
scheduled job; "ran but did nothing" and "did far less than planned" go RED.

THE ONE WRITER. record() is the only code that writes
~/.local/state/kipi/job-effect/<label>.jsonl. Two writers to one receipt file is a
race; every job calls this, none opens the file itself. A receipt write never raises
into the job: a job that did its work must not fail because the receipt dir is gone.
The reader treats a missing receipt as a job that stopped writing, so a silent write
failure still turns RED at the staleness bar.

THE READER. evaluate() is the one verdict, used by fleet-health-daily.py's
job-effect-red detector and by `python3 job_effect.py table`, so the table you read by
hand is the code the detector runs. Config: q-system/.q-system/job-effects.json.

Verdicts per job:
  RED   the last RUNS_IN_A_ROW receipts were each short (done == 0 with planned above
        red_when_done_zero_and_planned_gt, or done < red_when_done_below_fraction x
        planned); or the newest receipt is older than stale_after_intervals x the
        job's interval (it stopped writing); or it never wrote one and the grace
        since wired_at has passed.
  GREEN otherwise.
  PENDING  no receipt yet, inside the grace after wiring. Never read as GREEN in the table.

Two runs in a row, not one: one short run is a blip (a Linear 500, a busy tree); the
reaper's failure was 54 runs long. It also makes the RED fire once per state change:
tonight's replay (13/1 then 13/0) yields one RED, keyed by the job label, not two.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

STATE_ENV = "KIPI_JOB_EFFECT_DIR"
CONFIG = Path(__file__).resolve().parents[1] / "job-effects.json"
RUNS_IN_A_ROW = 2
DEFAULT_FRACTION = 0.5
DEFAULT_STALE_INTERVALS = 3
# Only the tail of a log is read: the reaper's .out grew past 10k lines.
LOG_TAIL_BYTES = 4 * 1024 * 1024


def state_dir() -> Path:
    raw = os.environ.get(STATE_ENV)
    return Path(raw) if raw else Path.home() / ".local" / "state" / "kipi" / "job-effect"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _safe_label(label: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9._-]+", label or ""):
        raise ValueError(f"job label {label!r} is not a plain launchd label")
    return label


def _under_test() -> bool:
    """Same test as fleet-health-daily.py's: PYTEST_CURRENT_TEST alone misses module-level
    and standalone test scripts (PR #1201 round 1, major 1)."""
    return bool(os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("KIPI_TEST") == "1"
                or "pytest" in sys.modules
                or os.path.basename((getattr(sys, "argv", None) or [""])[0]).startswith("test")
                # test-linear-dor-failure-reporting.py rewrites argv to the drafter's
                # own name before it calls main() in process, so argv alone let the
                # first wiring run append 7 fixture receipts to the live file (ASK-7791).
                or os.path.basename(getattr(sys.modules.get("__main__"), "__file__", "") or "").startswith("test"))


def record(label: str, planned: int, done: int, failed: int = 0, symptom=None) -> bool:
    """Append one receipt. Returns False (and says so on stderr) instead of raising."""
    # THE CHOKEPOINT GUARD, not a stub per caller: dozens of suites drive
    # spillover-linear-check, cap-ladder and the DoR drafter end to end, and each
    # would otherwise append a fixture run to the LIVE receipt the detector reads.
    if _under_test() and not os.environ.get(STATE_ENV):
        return False
    try:
        row = {"ts": _iso(_now()), "label": _safe_label(label), "planned": int(planned),
               "done": int(done), "failed": int(failed)}
        if symptom is not None:
            row["symptom"] = symptom
        d = state_dir()
        d.mkdir(parents=True, exist_ok=True)
        with open(d / f"{label}.jsonl", "a", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            fh.write(json.dumps(row, sort_keys=True) + "\n")
            fh.flush()
        print(f"job-effect: {label} planned={row['planned']} done={row['done']} failed={row['failed']}")
        return True
    except Exception as exc:  # noqa: BLE001 - the job's work is done; the receipt is not the job
        print(f"job-effect: receipt for {label} NOT written ({type(exc).__name__}: {exc}); "
              "fleet-health reads the missing receipt as stale", file=sys.stderr)
        return False


def load_config(path: Path | None = None) -> dict:
    return json.loads((path or CONFIG).read_text(encoding="utf-8"))


def _jsonl_receipts(label: str) -> list:
    p = state_dir() / f"{label}.jsonl"
    if not p.is_file():
        return []
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
            r["_ts"] = _parse(r["ts"])
            rows.append(r)
        except (ValueError, KeyError, TypeError):
            continue   # a torn line is skipped, not fatal; the next run writes a whole one
    return rows


def _cursor_seen_at(label: str, offset: int, mtime: datetime, now: datetime) -> datetime:
    """When this reader FIRST saw the newest receipt line at this byte offset.

    PR #1331 round 1, major: the line carries no timestamp, and using the log's mtime
    let any later output (an ALARM line, a reconcile line) refresh a receipt the job
    stopped printing, so a reaper that broke before its summary stayed GREEN forever.
    The cursor pins the first sighting; noise appended after it moves nothing. A first
    sighting takes the mtime, the best the log offers. Under test with no
    KIPI_JOB_EFFECT_DIR the cursor is read-free and write-free, like record().
    """
    if _under_test() and not os.environ.get(STATE_ENV):
        return mtime
    path = state_dir() / f"{_safe_label(label)}.log-cursor.json"
    try:
        cur = json.loads(path.read_text(encoding="utf-8"))
        if int(cur.get("offset", -1)) == offset:
            return _parse(cur["seen_at"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    seen = min(mtime, now)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"offset": offset, "seen_at": _iso(seen)}), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        print(f"job-effect: cursor for {label} not saved ({exc}); freshness falls back to mtime",
              file=sys.stderr)
    return seen


def _log_receipts(label: str, spec: dict, now: datetime | None = None) -> list:
    """Receipts from a line a job already prints. Older matches are only counted,
    never aged: staleness is judged on the newest receipt, dated by the cursor."""
    p = Path(os.path.expanduser(spec["path"]))
    if not p.is_file():
        return []
    with open(p, "rb") as fh:
        size = fh.seek(0, os.SEEK_END)
        base = max(0, size - LOG_TAIL_BYTES)
        fh.seek(base)
        data = fh.read()
    rx = re.compile(spec["pattern"].encode(), re.M)
    rows, last_offset = [], -1
    for m in rx.finditer(data):
        planned, done = int(m.group("planned")), int(m.group("done"))
        rows.append({"planned": planned, "done": done, "failed": max(planned - done, 0)})
        last_offset = base + m.start()
    if rows:
        mtime = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc)
        rows[-1]["_ts"] = _cursor_seen_at(label, last_offset, mtime, now or _now())
    return rows


def receipts(label: str, job: dict, now: datetime | None = None) -> list:
    src = job.get("receipt") or {"kind": "jsonl"}
    if src.get("kind") == "log_line":
        return _log_receipts(label, src, now)
    return _jsonl_receipts(label)


def is_short(r: dict, job: dict) -> bool:
    planned, done = int(r.get("planned", 0)), int(r.get("done", 0))
    zero_gt = int(job.get("red_when_done_zero_and_planned_gt", 0))
    fraction = float(job.get("red_when_done_below_fraction", DEFAULT_FRACTION))
    if planned > zero_gt and done == 0:
        return True
    return planned > 0 and done < fraction * planned


def evaluate(label: str, job: dict, rows: list, now: datetime | None = None) -> tuple:
    """(verdict, reason, latest_row_or_None). The one verdict for detector and table."""
    now = now or _now()
    interval = timedelta(seconds=int(job["interval_s"]))
    stale_after = interval * int(job.get("stale_after_intervals", DEFAULT_STALE_INTERVALS))
    if not rows:
        wired = _parse(job["wired_at"]) if job.get("wired_at") else None
        if wired is None or now - wired > stale_after:
            return "RED", (f"no receipt since wiring ({job.get('wired_at', 'unknown')}); "
                           f"the job ran without writing one, or did not run"), None
        return "PENDING", f"no receipt yet; grace runs to {_iso(wired + stale_after)}", None
    latest = rows[-1]
    ts = latest.get("_ts")
    if ts is not None and now - ts > stale_after:
        return "RED", (f"newest receipt {_iso(ts)} is older than {stale_after} "
                       f"({job.get('stale_after_intervals', DEFAULT_STALE_INTERVALS)} x interval): "
                       "the job stopped writing"), latest
    tail = rows[-RUNS_IN_A_ROW:]
    if len(tail) == RUNS_IN_A_ROW and all(is_short(r, job) for r in tail):
        runs = ", ".join(f"planned {r['planned']} done {r['done']}" for r in tail)
        return "RED", f"{RUNS_IN_A_ROW} runs in a row did far less than planned: {runs}", latest
    return "GREEN", f"planned {latest.get('planned')} done {latest.get('done')}", latest


def table(config: dict | None = None, now: datetime | None = None) -> list:
    """[(label, verdict, reason, latest)] for every configured job, in config order."""
    config = config if config is not None else load_config()
    out = []
    for label, job in config.get("jobs", {}).items():
        try:
            rows = receipts(label, job, now)
            verdict, reason, latest = evaluate(label, job, rows, now)
        except Exception as exc:  # noqa: BLE001 - an unreadable receipt is never GREEN
            verdict, reason, latest = "RED", f"could not read the receipt ({type(exc).__name__}: {exc})", None
        out.append((label, verdict, reason, latest))
    return out


def format_row(label: str, verdict: str, reason: str, latest) -> str:
    pd = (f"planned={latest.get('planned')} done={latest.get('done')} failed={latest.get('failed', 0)}"
          if latest else "planned=- done=-")
    return f"  {label:<36} {verdict:<7} {pd}  {reason}"


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] != ["table"]:
        print("usage: job_effect.py table   (exit 1 when any job is RED)", file=sys.stderr)
        return 2
    rows = table()
    print("job-effect:")
    for r in rows:
        print(format_row(*r))
    return 1 if any(v == "RED" for _, v, _, _ in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
