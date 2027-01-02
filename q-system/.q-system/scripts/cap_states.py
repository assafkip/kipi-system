"""cap_states.py: the one reader of cap-states.json, the cap ladder's state table.

The table is the contract. This module only loads it, counts a row's tries, and
answers the close rule. The finish-branch verb is the one GitHub read: the
ladder's finish row counts only while the PR on that branch is still open. The
finish-times verb reads only the ladder's state file: it prints each finish row's
issue and epoch second, with no GitHub call and no write. The module makes no
Linear or model call.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The one place for a ticket's builds before the ladder takes it. The worker, the ladder and
# the spillover check each typed their own 3 (ASK-3829). No environment is read (ASK-6627).
MAX_ATTEMPTS = 3


def _table_path() -> Path:
    # The real table sits one level above scripts/. A copy may keep it beside
    # the module, so the sibling is preferred when it exists.
    beside = HERE / "cap-states.json"
    if beside.is_file():
        return beside
    return HERE.parent / "cap-states.json"


def load() -> dict:
    """The whole table. A missing file, bad JSON or bad shape raises."""
    path = _table_path()
    with path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or not isinstance(data.get("states"), list):
        raise ValueError(f"{path}: no states list")
    if not isinstance(data.get("rules"), dict):
        raise ValueError(f"{path}: no rules")
    seen = set()
    for row in data["states"]:
        if not isinstance(row, dict) or not row.get("id"):
            raise ValueError(f"{path}: a state row has no id")
        if row["id"] in seen:
            raise ValueError(f"{path}: duplicate state {row['id']}")
        seen.add(row["id"])
        if not row.get("actor") or not row.get("exit"):
            raise ValueError(f"{path}: {row['id']} has no actor or exit")
        if row.get("tries") is None and not row.get("bounded_by"):
            raise ValueError(f"{path}: {row['id']} has no tries or bounded_by")
    return data


def state_row(state_id: str) -> dict:
    for row in load()["states"]:
        if row["id"] == state_id:
            return row
    raise ValueError(f"unknown cap state {state_id!r}")


def _pr_number(pr):
    if isinstance(pr, dict):
        return pr.get("number")
    return pr


def _key(slug, pr, head: str, state_id: str) -> str:
    # The table's exact key shape: f"{slug}#{pr}@{head}:{state_id}".
    return f"{slug}#{_pr_number(pr)}@{head}:{state_id}"


def _head(pr) -> str:
    if isinstance(pr, dict):
        return str(pr.get("headRefOid") or pr.get("head") or pr.get("head_sha") or "")
    return ""


def tries_used(row: dict, state_id: str, slug, pr, head: str = "") -> int:
    """How many tries this state has recorded at this head."""
    states = (row or {}).get("states") or {}
    return int(states.get(_key(slug, pr, head or _head(pr), state_id), 0) or 0)


def tries_left(row: dict, state_id: str, slug, pr, head: str = "") -> bool:
    """True while this state may still act at this head."""
    spec = state_row(state_id)
    tries = spec.get("tries")
    if tries is None:
        return True
    return tries_used(row, state_id, slug, pr, head) < int(tries)


def enter(report: list, row: dict, state_id: str, issue: str, pr, slug, note, **extra):
    """Record one state row and count this apply run's try at this head.

    own_used is for a state with its own counter (head_reviews, judge_tries):
    pass the count from BEFORE this run, and enter reports it without adding a
    second try. Returns True when the row's tries were already used.
    """
    spec = state_row(state_id)
    head = str(extra.pop("head", "") or _head(pr))
    key = _key(slug, pr, head, state_id)
    tries = spec.get("tries")
    states = row.setdefault("states", {})
    own_used = extra.pop("own_used", None)
    before = int(states.get(key, 0) or 0)
    exhausted = bool(tries is not None and before >= int(tries))
    if own_used is not None:
        try:
            own_before = max(0, int(own_used))
        except (TypeError, ValueError):
            own_before = 0
        exhausted = bool(tries is not None and own_before >= int(tries))
        count = own_before if exhausted else own_before + 1
    else:
        count = before + 1
    # Dict order is newest last: a touched key moves to the end, then the
    # oldest keys beyond twenty are dropped.
    states.pop(key, None)
    states[key] = count
    for old in list(states)[:-20]:
        states.pop(old, None)

    actor = extra.pop("actor", spec.get("actor", ""))
    waiting_on = extra.pop("waiting_on", None)
    is_wait = bool(extra.pop("wait", False))
    if waiting_on is not None:
        is_wait = True
    entry = {
        "issue": issue,
        "rung": extra.pop("rung", (row or {}).get("rung", 0)),
        "state": state_id,
        "actor": actor,
        "pr": _pr_number(pr) if pr is not None else extra.pop("pr", None),
        "red": bool(extra.pop("red", False)),
    }
    if is_wait:
        entry["waiting_on"] = waiting_on if waiting_on is not None else (note or "")
    elif note:
        entry["note"] = note
    if exhausted:
        entry["red"] = True
        entry["exhausted"] = True
    entry.update(extra)
    report.append(entry)
    return exhausted


def may_close(state_id: str, facts) -> bool:
    """True only when this row may close and its close rule holds.

    facts: gate_ok, live_head, decided_head, finish_over, compared_head. A missing or empty fact the rule needs is False.
    """
    spec = state_row(state_id)
    if not spec.get("closes"):
        return False
    if not isinstance(facts, dict):
        return False
    live = facts.get("live_head")
    if not live:
        return False
    # THE BRANCH MUST STILL EXIST AT THE HEAD THE CLOSE READS. A missing,
    # moved or unreadable remote head is not permission to close.
    if facts.get("remote_head") != live:
        return False
    if state_id in ("decide_due", "close_interrupted"):
        decided = facts.get("decided_head")
        return bool(facts.get("gate_ok") is True and decided and live == decided
                    and facts.get("finish_over") is True)
    if state_id == "superseded":
        compared = facts.get("compared_head")
        return bool(compared and live == compared)
    if state_id == "ticket_canceled":
        return True
    return False


def finish_ran(records_path, slug, pr) -> bool:
    """True only for an append-only finish record that says this PR ran."""
    try:
        fh = open(records_path, encoding="utf-8")
    except OSError:
        return False
    with fh:
        for raw in fh:
            if not raw.strip():
                continue
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(row, dict) or row.get("slug") != slug:
                continue
            if str(row.get("pr")) != str(pr) or row.get("outcome") != "ran":
                continue
            if row.get("run_id") or row.get("run id"):
                return True
    return False


def record_finish(records_path, row: dict) -> None:
    """Append one finish record in one O_APPEND write."""
    path = Path(records_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(row, sort_keys=True) + "\n").encode()
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def _ladder_state_path() -> Path:
    env = os.environ.get("CAP_LADDER_STATE")
    if env:
        return Path(env)
    return Path.home() / ".local/state/kipi/cap-ladder/state.json"


NO_FINISH = 4    # the finish-branch verb's exit code for "no finish is pending"


def _gh_pr_list(slug: str, *more: str) -> tuple[int, str]:
    """0 and gh's answer, or 3 when GitHub could not be read."""
    args = shlex.split(os.environ.get("CAP_LADDER_GH", "")) or ["gh"]
    args += ["pr", "list"]
    args += ["-R", slug] if slug else shlex.split(os.environ.get("KIPI_GH_REPO_ARGS", ""))
    try:
        proc = subprocess.run(args + list(more), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return 3, ""
    return (3, "") if proc.returncode else (0, proc.stdout.strip())


def _finish_row_branch(issue: str, slug: str) -> tuple[int, str]:
    """The finish branch for this issue, when its state row and an open PR agree.

    0 and the branch: the ladder row holds finish.branch and GitHub shows an
    OPEN PR on it. 1 and nothing: no finish is pending. 3 and nothing: the
    state or the GitHub read failed, so "no finish" is not an answer.
    """
    path = _ladder_state_path()
    try:
        with path.open(encoding="utf-8") as fh:
            state = json.load(fh)
    except FileNotFoundError:
        return 1, ""
    except (OSError, ValueError):
        return 3, ""
    if not isinstance(state, dict):
        return 3, ""
    row = state.get(issue)
    if not isinstance(row, dict):
        return 1, ""
    finish = row.get("finish")
    if not isinstance(finish, dict):
        return 1, ""
    branch = finish.get("branch")
    if not isinstance(branch, str) or not branch:
        return 1, ""
    code, out = _gh_pr_list(slug, "--head", branch, "--state", "open", "--json", "number", "-q", ".[0].number")
    if code or not out:
        return code or 1, ""
    return 0, branch


def finish_branch(issue: str, slug: str) -> tuple[int, str]:
    """The branch this ticket's next run works on when it is not sana/<id>, as (code, branch).

    The ladder's finish row first, then an open PR that waits for its cut."""
    code, branch = _finish_row_branch(issue, slug)
    return too_big_branch(issue, slug) if code == 1 else (code, branch)


def too_big_branch(issue: str, slug: str) -> tuple[int, str]:
    """The ticket's sana/<id>-<suffix> branch whose open PR was refused as too big at its head.

    Chief PR 1054 stood still from 2026-12-28: every reader asked for sana/ask-7259, found no open PR, and
    the ladder waited 35 runs for the cut. GitHub is asked only in a repo that holds such a refusal."""
    folder = Path(os.environ.get("KIPI_STATE_DIR") or Path.home() / ".config/kipi") / "pr-reviews"
    refused = {}
    for path in folder.glob("*.refused.json"):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("slug") == slug and str(rec.get("reason")).startswith("too big: "):
            refused[str(rec.get("pr"))] = rec
    if not refused:
        return 1, ""
    code, out = _gh_pr_list(slug, "--state", "open", "--limit", "200", "--json", "number,headRefName,headRefOid")
    if code:
        return code, ""
    spec = importlib.util.spec_from_file_location("review_rounds_for_cap_states", HERE / "review-rounds.py")
    rounds = importlib.util.module_from_spec(spec)
    try:
        prs = sorted(json.loads(out or "[]"), key=lambda p: p["number"])
        spec.loader.exec_module(rounds)
    except (OSError, ValueError, KeyError, TypeError):
        return 3, ""
    if any(pr["headRefName"].lower() == f"sana/{issue.lower()}" for pr in prs):
        return 1, ""   # that one is the worker's next step; the big one beside it waits
    for pr in prs:
        if (str(pr["number"]) in refused and pr["headRefName"].lower().startswith(f"sana/{issue.lower()}-")
                and rounds.read_refusal(str(folder), slug, str(pr["number"]), pr["headRefOid"])):
            return 0, pr["headRefName"]
    return 1, ""


def _iso_epoch(value):
    """Epoch seconds for an ISO time, or None. A time without an offset is UTC."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    try:
        return int(parsed.astimezone(timezone.utc).timestamp())
    except (OverflowError, OSError, ValueError):
        return None


def finish_times() -> tuple[int, str]:
    """Issue and epoch second for each ladder row whose finish is usable.

    0 and the lines: only rows with a non-empty finish.branch and an ISO
    finish.at are listed. A missing state file is no rows. 3 and nothing: the
    state cannot be read, so the caller must not treat it as "no finishes".
    """
    path = _ladder_state_path()
    try:
        with path.open(encoding="utf-8") as fh:
            state = json.load(fh)
    except FileNotFoundError:
        return 0, ""
    except (OSError, ValueError):
        return 3, ""
    if not isinstance(state, dict):
        return 3, ""
    lines = []
    for issue, row in state.items():
        if not isinstance(row, dict):
            continue
        finish = row.get("finish")
        if not isinstance(finish, dict):
            continue
        branch = finish.get("branch")
        if not isinstance(branch, str) or not branch:
            continue
        at = _iso_epoch(finish.get("at"))
        if at is None:
            continue
        lines.append(f"{issue}\t{at}")
    return 0, "".join(line + "\n" for line in lines)


def finish_times_verb(argv: list) -> int:
    ap = argparse.ArgumentParser(prog="cap_states.py finish-times")
    ap.parse_args(argv)
    rc, out = finish_times()
    if rc == 0:
        sys.stdout.write(out)
    return rc


def finish_branch_verb(argv: list) -> int:
    ap = argparse.ArgumentParser(prog="cap_states.py finish-branch")
    ap.add_argument("--issue", required=True)
    ap.add_argument("--slug", required=True)
    args = ap.parse_args(argv)
    rc, branch = finish_branch(args.issue, args.slug)
    if rc == 0:
        print(branch)
    # Python itself exits 1 on a crash, so 1 must never mean "no finish": the callers
    # would reset the PR's lane on it. Only 0 and NO_FINISH are answers (PR #1508).
    return NO_FINISH if rc == 1 else rc


def review_rounds_max() -> int:
    spec = importlib.util.spec_from_file_location("review_rounds_limit", HERE / "review-rounds.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.DEFAULT_MAX


def main(argv: list | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:1] == ["finish-branch"]:
        return finish_branch_verb(raw[1:])
    if raw[:1] == ["finish-times"]:
        return finish_times_verb(raw[1:])
    if raw == ["limits"]:   # "<attempts> <review rounds>" for the worker, a shell script
        print(MAX_ATTEMPTS, review_rounds_max())
        return 0
    print("usage: cap_states.py finish-branch --issue ASK-1 --slug o/r\n"
          "       cap_states.py finish-times | limits", file=sys.stderr)
    return 2


def runs_path(records_path=None) -> Path:
    """Where run records live: CAP_LADDER_RUNS, else beside finish-runs.jsonl."""
    if records_path is not None:
        return Path(records_path)
    env = os.environ.get("CAP_LADDER_RUNS")
    if env:
        return Path(env)
    finish = os.environ.get("CAP_LADDER_FINISH_RUNS")
    if finish:
        return Path(finish).parent / "runs.jsonl"
    return Path.home() / ".local/state/kipi/cap-ladder/runs.jsonl"


def record_run(records_path, row: dict | None = None) -> None:
    """Append one worker/finish run record in one O_APPEND write.

    Called as record_run(path, row), or record_run(row) with runs_path().
    """
    if row is None:
        row = records_path
        records_path = runs_path()
    path = Path(records_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(row, sort_keys=True) + "\n").encode()
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def _at_time(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def run_ended(slug, pr, head: str, since, records_path=None):
    """True when a run ended on this slug/PR with the head unmoved.

    None means the record file exists but cannot be read. A missing file is
    no record (False). Torn lines are skipped. "refused" and "failed" are
    not ended runs: a usage limit or an env halt did not do the work.
    """
    path = runs_path(records_path)
    try:
        fh = open(path, encoding="utf-8")
    except FileNotFoundError:
        return False
    except OSError:
        return None
    newer_than = _at_time(since)
    with fh:
        for raw in fh:
            if not raw.strip():
                continue
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(row, dict) or row.get("slug") != slug:
                continue
            if str(row.get("pr")) != str(pr) or not row.get("run_id"):
                continue
            if row.get("head_before") != head or row.get("head_after") != head:
                continue
            if row.get("outcome") in ("refused", "failed"):
                continue
            at = _at_time(row.get("at"))
            if newer_than is not None:
                if at is None or at <= newer_than:
                    continue
            elif not row.get("at"):
                continue
            return True
    return False


if __name__ == "__main__":
    sys.exit(main())
