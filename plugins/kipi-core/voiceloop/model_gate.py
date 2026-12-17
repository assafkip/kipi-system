"""model_gate -- a call-count gate in front of every headless model call.

why this shape: the dollar-based gate (PR #504) kept growing new defects every
review round: cost estimates, in-flight settlement, torn lines, alert retries.
A count needs none of that. One line per admitted call, two limits, one alert.

    check(job, item=None) -> {"admit": bool, "mode": str, "reason": str|None}

* Counts admitted calls per job (the usage ledger's `job`) per UTC day, and across the fleet per day.
* Ledger: one JSON line per admitted call, in one append-only file per UTC day
  under KIPI_MODEL_GATE_DIR (default ~/.config/kipi/model-gate/). Sharded by
  day so a check reads one day of lines, not the whole history. File-locked.
* Mode: report (log + alert, admit anyway) until ENFORCE_FROM, then enforce.
  KIPI_MODEL_GATE_MODE overrides; an unknown value means enforce.
* Alert: at most one per (job, day) through slack-notify.sh. The "alerted" line
  is written BEFORE the send, so a failed send is logged and never retried.
* A ledger check() cannot read or write: _ledger_error() admits in report
  mode, refuses otherwise, one alert per day through an O_EXCL marker file.

CLI, run by model-gate.sh: `python3 -m voiceloop.model_gate check --job J
[--item I]` exits 0 on admit, 3 on refuse. Tests: tests/test_model_gate.py.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import fcntl
import json
import os
import subprocess
import sys
import tempfile

# why these numbers: the first defaults (2486 / 2519) were x1.5 of the busiest
# day in the window, and that day, 2026-10-01, WAS the runaway (critic.judge()
# 1180 calls, revise 271, fleet 1679). A cap derived from the incident cannot stop
# it. The second try (150 / 300) sat BELOW an ordinary day once voiceloop calls
# were logged (PR #509 review): it would have refused normal work.
# Derived 2026-10-03 from usage-ledger.jsonl, normal days since voiceloop logging
# began, 2026-10-01 excluded: 09-30 (279), 10-02 (412), 10-03 (115, partial).
#   per job: normal max 213 (one caller, 09-30) -> 2x, rounded down = 400
#   fleet:   normal max 412 (10-02)             -> 2x, rounded down = 800
# Both sit at or under half the runaway (1180 / 1679). A "job" is the usage
# ledger's `job` field (CHIEF_JOB or the caller name, e.g. critic.judge()), not
# the bot, so one looping caller stops without starving the rest of its bot.
# why it stays when the fleet cap went: RULE-2026-12-16-KEEPCAP, founder "It should exist. Yes"
# (ASK-7279). The size may change; None or 0 may not. Pinned by tests/test_per_job_cap_ruling.py.
PER_JOB_DEFAULT = 400
# No fleet-wide ceiling by default (RULE-2026-12-04-A, founder: "I never asked for this cap.
# It doesn't need to exist."). The 800 default starved the reading lanes on 2026-12-04.
# KIPI_MODEL_GATE_FLEET still sets one explicitly.
FLEET_DEFAULT = None
ENFORCE_FROM = "2026-10-10"
#: The alert key for a fleet-wide breach. Not a valid job name, so it cannot collide.
FLEET_KEY = "*fleet*"
REFUSE = 3


def _today(now=None) -> str:
    return (now or _dt.datetime.now(_dt.timezone.utc)).strftime("%Y-%m-%d")


def mode(day: str | None = None) -> str:
    raw = os.environ.get("KIPI_MODEL_GATE_MODE", "").strip()
    if not raw:
        return "report" if (day or _today()) < ENFORCE_FROM else "enforce"
    # A typo must not quietly switch enforcement off.
    return raw if raw in ("report", "enforce") else "enforce"


def _limit(env: str, default: int | None) -> int | None:
    raw = os.environ.get(env, "").strip()
    return int(raw) if raw.isdigit() else default


def _under_pytest() -> bool:
    # sys.modules, not PYTEST_CURRENT_TEST: the usage-ledger suites delete that
    # variable to drive run_model with a stub binary, which reaches this gate.
    return "pytest" in sys.modules


def gate_dir() -> str:
    explicit = os.environ.get("KIPI_MODEL_GATE_DIR")
    if explicit:
        return explicit
    # A suite that did not name a gate dir must never count in the live ledger
    # and eat the fleet's real budget: give it a throwaway one per process.
    if _under_pytest():
        return os.path.join(tempfile.gettempdir(), f"kipi-model-gate-pytest-{os.getpid()}")
    return os.path.join(os.path.expanduser("~"), ".config", "kipi", "model-gate")


_SENDER = os.path.join("q-system", ".q-system", "scripts", "slack-notify.sh")


def _sender() -> str | None:
    """The fleet alert script, from a source checkout or from a plugin install.

    why the second rung (ASK-2442): Claude runs this module from the plugin cache,
    cache/kipi/kipi-core/<ver>/voiceloop/, where three levels up is cache/kipi and
    there is no q-system. The send exited 127 and every refusal alert from an
    installed plugin was lost. The marketplace clone Claude records for `kipi` is
    a full kipi-system checkout, so it carries the sender; read the record rather
    than hardcode its path, the same move chief made for kipi-core in its PR #64.
    """
    if os.environ.get("KIPI_NOTIFY"):
        return os.environ["KIPI_NOTIFY"]
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [os.path.join(here, "..", "..", "..", _SENDER)]
    plugins = os.path.join(os.path.expanduser("~"), ".claude", "plugins")
    try:
        with open(os.path.join(plugins, "known_marketplaces.json"), encoding="utf-8") as fh:
            loc = (json.load(fh).get("kipi") or {}).get("installLocation")
        if isinstance(loc, str) and loc:
            candidates.append(os.path.join(loc, _SENDER))
    except (OSError, ValueError, AttributeError):
        pass  # a missing or odd record must cost the alert, never the gate's verdict
    # Last rung, the conventional clone path: a Claude upgrade that reshapes the
    # record must not silently lose the alert again (PR #510 review).
    candidates.append(os.path.join(plugins, "marketplaces", "kipi", _SENDER))
    return next((c for c in candidates if os.path.isfile(c)), None)


def _notify(text: str) -> None:
    """One send, never retried. The caller already recorded that it alerted."""
    if not os.environ.get("KIPI_NOTIFY") and _under_pytest():
        return  # a suite never files a real ticket
    script = _sender()
    if script is None:
        print(f"model_gate: no alert sender found (no q-system beside the plugin, no kipi "
              f"marketplace record); not sent: {text}", file=sys.stderr)
        return
    try:
        rc = subprocess.run(["bash", script, text], capture_output=True, timeout=30).returncode
    except (OSError, subprocess.SubprocessError) as exc:
        rc = repr(exc)
    if rc != 0:
        print(f"model_gate: alert not sent ({rc}); not retried: {text}", file=sys.stderr)


def _ledger_error(job: str, day: str, m: str, exc: Exception) -> dict:
    # PR #874 review, minor: an unusable ledger must not refuse his own request either.
    admit = m == "report" or _norm_job(job) == HAND_DOOR_JOB
    print(f"model_gate: ledger unusable ({exc}); {'admitting' if admit else 'refusing'} {job}",
          file=sys.stderr)
    # One alert per day. The marker lives outside the ledger dir, since that dir
    # is the thing that just failed; if the marker cannot be made, stay quiet
    # rather than alert on every call.
    marker = os.path.join(os.environ.get("KIPI_MODEL_GATE_MARKER_DIR") or tempfile.gettempdir(),
                          f"kipi-model-gate-ledger-error-{day}")
    try:
        os.close(os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
    except OSError:
        return {"admit": admit, "mode": m, "reason": "ledger-error"}
    # The one alert a day states what the MODE does to the fleet, never what happened to the
    # job that tripped it: a hand-door call first read "admitting" and the alert budget kept
    # that line budgeted while every other job was refused (RULE-2026-12-16-LOUDCAP).
    fleet = "admitting" if m == "report" else "refusing"
    _notify(f"model gate: ledger unusable ({type(exc).__name__}); mode {m}, "
            f"{fleet} calls until it is fixed (his own requests are always admitted)")
    return {"admit": admit, "mode": m, "reason": "ledger-error"}


#: The job a request the founder makes himself runs as (social idea, /voiceloop). ASK-5586,
#: RULE-2026-11-23-B: that text passes through him before it goes anywhere, so the gate counts
#: its calls and never refuses them. why: on 2026-11-23 his own Substack request was refused at
#: 800/800 fleet calls the automated jobs had spent. Every other job keeps both limits.
HAND_DOOR_JOB = "hand-door"
#: Past this many hand-door calls in a UTC day the gate alerts once (and still admits). PR #639
#: review round 1: an exempt job that still counted toward the fleet starved the capped jobs and
#: its spend raised no alert. Counted apart, never refused, one alert naming hand-door.
HAND_DOOR_ALERT_DEFAULT = 400


def _norm_job(job) -> str:
    return str(job or "").strip().lower()


def check(job: str, item: str | None = None, now=None) -> dict:
    day = _today(now)
    m = mode(day)
    per_job = _limit("KIPI_MODEL_GATE_PER_JOB", PER_JOB_DEFAULT)
    fleet = _limit("KIPI_MODEL_GATE_FLEET", FLEET_DEFAULT)
    path = os.path.join(gate_dir(), f"{day}.jsonl")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a+", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            fh.seek(0)
            job_n = fleet_n = 0
            alerted_keys = set()
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue  # a torn line is skipped, never fatal
                if row.get("kind") == "call":
                    # hand-door calls are counted apart: they never spend the shared pool.
                    fleet_n += _norm_job(row.get("job")) != HAND_DOOR_JOB
                    job_n += _norm_job(row.get("job")) == _norm_job(job)
                elif row.get("kind") == "alerted":
                    alerted_keys.add(_norm_job(row.get("job")))
            reason = None
            hand_alert = None
            if _norm_job(job) == HAND_DOOR_JOB:
                job = HAND_DOOR_JOB
                reason = None
                if job_n >= _limit("KIPI_MODEL_GATE_HAND_DOOR_ALERT", HAND_DOOR_ALERT_DEFAULT) \
                        and HAND_DOOR_JOB not in alerted_keys:
                    hand_alert = (f"hand-door at {job_n} calls today, past its reserve; "
                                  "admitted, his own requests are never refused")
            elif job_n >= per_job:
                reason = f"job {job} at {job_n}/{per_job} calls today"
            elif fleet is not None and fleet_n >= fleet:
                reason = f"fleet at {fleet_n}/{fleet} calls today (first over: job {job})"
            # A fleet breach is ONE event, so it alerts under one key. Keyed on the job,
            # one breach filed one identical ticket per distinct caller (PR #509 review).
            alert_key = FLEET_KEY if reason and job_n < per_job else _norm_job(job)
            alerted = alert_key in alerted_keys
            admit = reason is None or m == "report"
            stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            out = []
            if reason and not alerted:
                out.append({"kind": "alerted", "job": alert_key, "ts": stamp, "reason": reason})
            if hand_alert:
                out.append({"kind": "alerted", "job": HAND_DOOR_JOB, "ts": stamp,
                            "reason": hand_alert})
            if admit:
                out.append({"kind": "call", "job": job, "item": item, "ts": stamp})
            fh.write("".join(json.dumps(r) + "\n" for r in out))
            fh.flush()
    except OSError as exc:
        return _ledger_error(job, day, m, exc)
    if hand_alert:
        _notify(f"model gate ({m}): {hand_alert}")
    if reason and not alerted:
        _notify(f"model gate ({m}): {reason}; "
                f"{'admitted, report-only until ' + ENFORCE_FROM if admit else 'calls refused'}")
    return {"admit": admit, "mode": m, "reason": reason}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="model_gate")
    ap.add_argument("cmd", choices=["check"])
    ap.add_argument("--job", required=True)
    ap.add_argument("--item")
    a = ap.parse_args(argv)
    row = check(a.job, a.item)
    print(json.dumps(row))
    return 0 if row["admit"] else REFUSE


if __name__ == "__main__":
    sys.exit(main())
