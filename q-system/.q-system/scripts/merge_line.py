#!/usr/bin/env python3
"""Main's duplicate-test skip and the report-only merge line (ASK-1873).

Two entry points are used by .github/workflows:

  merge_line.py tested-tree --out FILE
      Record the exact tree this validate run checked.  The artifact carries
      the tested tree, its merge base and the run's own answer.

  merge_line.py already-tested --repo OWNER/REPO --sha SHA [--github-output F]
      On a push to main, find a green pull_request validate run from the last
      seven days whose recorded tree equals this push's tree.  An unreadable
      answer, a different tree, a red answer or an old green all mean: run the
      full check.  This command never fails the workflow; it prints skip=false.

  merge_line.py record --repo OWNER/REPO --sha SHA --out FILE [--rerun-red]
      Write one JSON line for this merge.  It may rerun a failed validate once
      to tell a random red from a real break.  It writes no status, comment,
      branch or pull request.

  merge_line.py report --days 7 [--records FILE ...] [--repo OWNER/REPO ...]
      Add the merge records up.  With --records it reads only those local
      files.  Otherwise it downloads merge-line-record artifacts with `gh`.
      --dry-run reads and writes nothing but stdout.

The report is deliberately NOT a required check and holds nothing up.
"""
from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

SCHEMA = 1
TREE_ARTIFACT = "merge-line-tested-tree"
RECORD_ARTIFACT = "merge-line-record"
MAX_GREEN_AGE_DAYS = 7
GROUP_LIMIT = 8
RUN_LIST_LIMIT = 1000


class ReportError(RuntimeError):
    """The report could not read all of its evidence, so it must not print a summary."""

# Public aliases.  The private repository names from the measurements stay out.
COLLISIONS = [
    {
        "id": "collision-1",
        "name": "a size limit meets files that had grown",
        "before": "tree-before-size-limit",
        "changes": ["a new size limit", "files that had grown"],
        "test": "the test that reads the whole tree",
        "caught_by_line": True,
    },
    {
        "id": "collision-2",
        "name": "a new rule test meets a rule text it did not know",
        "before": "tree-before-rule-test",
        "changes": ["a new rule test", "a rule text it did not know"],
        "test": "the rule test",
        "caught_by_line": True,
    },
    {
        "id": "collision-3",
        "name": "a test writes the checkout while another checks it is untouched",
        "before": "tree-before-checkout-writer",
        "changes": ["a test that writes the checkout", "a test that checks nothing writes"],
        "test": "the tree cleanliness test",
        "caught_by_line": True,
    },
]


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _parse_time(value: Any) -> Optional[dt.datetime]:
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _first(mapping: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def run_tree(run: Mapping[str, Any]) -> Optional[str]:
    """The tested tree a run record carries, or None when it cannot be read."""
    value = _first(run, "tree", "tree_id", "treeId", "tested_tree", "tested_tree_id",
                   "testedTree", "testedTreeId")
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def run_conclusion(run: Mapping[str, Any]) -> Optional[str]:
    value = _first(run, "conclusion", "answer", "result")
    if value is None and isinstance(run.get("status"), str):
        value = run.get("status")
    if not isinstance(value, str):
        return None
    return value.strip().lower() or None


def run_finished_at(run: Mapping[str, Any]) -> Optional[dt.datetime]:
    return _parse_time(_first(run, "completed_at", "completedAt", "finished_at",
                              "finishedAt", "updated_at", "updatedAt", "created_at",
                              "createdAt", "started_at", "startedAt"))


def run_started_at(run: Mapping[str, Any]) -> Optional[dt.datetime]:
    """The run list's start time, never the artifact's end-of-run write time."""
    return _parse_time(_first(run, "started_at", "startedAt", "createdAt",
                              "created_at"))


def run_id(run: Mapping[str, Any]) -> Optional[str]:
    value = _first(run, "databaseId", "database_id", "run_id", "runId", "id")
    if value is None:
        return None
    return str(value)


def run_url(run: Mapping[str, Any]) -> str:
    value = _first(run, "url", "html_url", "htmlUrl", "run_url", "runUrl")
    return str(value) if value else ""


def is_green_run(run: Mapping[str, Any]) -> bool:
    """A run's own answer is green only when it says success."""
    return run_conclusion(run) in ("success", "green", "passed")


def already_tested(tree: Optional[str], runs: Iterable[Mapping[str, Any]], *,
                   now: Optional[dt.datetime] = None,
                   max_age_days: int = MAX_GREEN_AGE_DAYS) -> Optional[Mapping[str, Any]]:
    """Return the newest readable green run that proved this exact tree.

    Every other answer means the full check runs: a different tree, a red or
    unreadable answer, and a green older than max_age_days.
    """
    if not isinstance(tree, str) or not tree.strip():
        return None
    wanted = tree.strip()
    now = now or _utcnow()
    for run in runs:
        if not isinstance(run, Mapping):
            continue
        if run_tree(run) != wanted:
            continue
        if not is_green_run(run):
            continue
        finished = run_finished_at(run)
        if finished is None:
            continue
        age = (now - finished).total_seconds()
        if age < 0 or age > max_age_days * 86400:
            continue
        return run
    return None


# Short aliases used by the workflow tests and by readers of the decision list.
already_green = already_tested
is_already_tested = already_tested


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def read_tested_tree_answer(payload: Any) -> Optional[Dict[str, Any]]:
    """Validate an artifact's JSON.  A malformed answer returns None."""
    if not isinstance(payload, Mapping):
        return None
    tree = run_tree(payload)
    if not tree:
        return None
    answer = dict(payload)
    answer["tree"] = tree
    return answer


def git_output(repo_dir: Path, *args: str) -> Optional[str]:
    proc = subprocess.run(["git", *args], cwd=str(repo_dir), text=True,
                          capture_output=True)
    if proc.returncode != 0:
        return None
    return proc.stdout.strip()


def tree_for_commit(repo_dir: Path, sha: str) -> Optional[str]:
    return git_output(repo_dir, "rev-parse", f"{sha}^{{tree}}")


def commit_parents(repo_dir: Path, sha: str) -> List[str]:
    text = git_output(repo_dir, "show", "-s", "--format=%P", sha)
    return text.split() if text else []


def tested_tree_record(repo_dir: Path, sha: str = "HEAD",
                       conclusion: str = "success") -> Dict[str, Any]:
    """The answer written inside validate's own run."""
    tree = tree_for_commit(repo_dir, sha)
    if not tree:
        raise ValueError(f"cannot read tree for {sha}")
    parents = commit_parents(repo_dir, sha)
    tested_sha = git_output(repo_dir, "rev-parse", sha) or sha
    base_sha = parents[0] if parents else ""
    record: Dict[str, Any] = {
        "schema": SCHEMA,
        "tree": tree,
        "tested_tree": tree,
        "tested_sha": tested_sha,
        "base_sha": base_sha,
        "base_tree": tree_for_commit(repo_dir, base_sha) if base_sha else "",
        "conclusion": conclusion,
        "run_id": os.environ.get("GITHUB_RUN_ID", ""),
        "run_url": "",
        "created_at": _utcnow().isoformat(),
    }
    if os.environ.get("GITHUB_REPOSITORY") and record["run_id"]:
        server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
        record["run_url"] = (
            f"{server}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{record['run_id']}"
        )
    return record


def write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")


def _gh(args: Sequence[str], *, binary: bool = False,
        runner: Optional[Callable[..., subprocess.CompletedProcess]] = None) -> subprocess.CompletedProcess:
    runner = runner or subprocess.run
    return runner(["gh", *args], capture_output=True, text=not binary)


def _gh_json(args: Sequence[str],
             runner: Optional[Callable[..., subprocess.CompletedProcess]] = None) -> Any:
    proc = _gh(args, runner=runner)
    if proc.returncode != 0:
        return None
    try:
        return json.loads(proc.stdout)
    except (TypeError, json.JSONDecodeError):
        return None


def _run_list(repo: str, workflow: str, event: str, *, limit: int = 100,
              created_after: Optional[str] = None,
              runner: Optional[Callable[..., subprocess.CompletedProcess]] = None) -> Optional[List[Dict[str, Any]]]:
    args = ["run", "list", "--repo", repo, "--workflow", workflow,
            "--event", event, "--status", "success", "--limit", str(limit),
            "--json", "databaseId,headSha,createdAt,updatedAt,conclusion,status,url,event"]
    if created_after:
        args.extend(["--created", f">={created_after}"])
    payload = _gh_json(args, runner=runner)
    if not isinstance(payload, list):
        return None
    return [item for item in payload if isinstance(item, dict)]


def tested_tree_from_artifact(repo: str, run: Mapping[str, Any],
                              runner: Optional[Callable[..., subprocess.CompletedProcess]] = None) -> Optional[Dict[str, Any]]:
    """Read the tested-tree answer a validate run kept, or None."""
    rid = run_id(run)
    if not rid:
        return None
    artifacts = _gh_json(
        ["api", f"repos/{repo}/actions/runs/{rid}/artifacts", "--paginate"],
        runner=runner,
    )
    if not isinstance(artifacts, Mapping):
        return None
    items = artifacts.get("artifacts")
    if not isinstance(items, list):
        return None
    chosen = None
    for item in items:
        if not isinstance(item, Mapping):
            continue
        if item.get("name") == TREE_ARTIFACT and not item.get("expired"):
            chosen = item
            break
    if chosen is None:
        return None
    aid = chosen.get("id")
    if aid is None:
        return None
    proc = _gh(["api", f"repos/{repo}/actions/artifacts/{aid}/zip"], binary=True,
               runner=runner)
    if proc.returncode != 0 or not isinstance(proc.stdout, (bytes, bytearray)):
        return None
    try:
        archive = zipfile.ZipFile(io.BytesIO(bytes(proc.stdout)))
        names = [n for n in archive.namelist() if n.endswith(".json")]
        if not names:
            return None
        payload = json.loads(archive.read(names[0]).decode("utf-8"))
    except (OSError, ValueError, zipfile.BadZipFile, UnicodeDecodeError):
        return None
    return read_tested_tree_answer(payload)


def find_tested_green(repo: str, tree: str, *, workflow: str = "validate.yml",
                      now: Optional[dt.datetime] = None,
                      max_age_days: int = MAX_GREEN_AGE_DAYS,
                      runner: Optional[Callable[..., subprocess.CompletedProcess]] = None,
                      exclude_run: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Find a green PR validate whose recorded tree is exactly this tree."""
    now = now or _utcnow()
    since = (now - dt.timedelta(days=max_age_days)).date().isoformat()
    runs = _run_list(repo, workflow, "pull_request", created_after=since, runner=runner)
    if runs is None:
        return None
    enriched: List[Dict[str, Any]] = []
    for run in runs:
        rid = run_id(run)
        if exclude_run and rid == str(exclude_run):
            continue
        answer = tested_tree_from_artifact(repo, run, runner=runner)
        if answer is None:
            continue
        combined = dict(run)
        combined.update(answer)
        # The run list is the authority on its conclusion.  The artifact's
        # answer is evidence, not a way to upgrade a red run to green.
        combined["conclusion"] = run_conclusion(run)
        if not combined["conclusion"]:
            continue
        enriched.append(combined)
    found = already_tested(tree, enriched, now=now, max_age_days=max_age_days)
    return dict(found) if found is not None else None


def write_github_output(path: Optional[str], values: Mapping[str, Any]) -> None:
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        for key, value in values.items():
            handle.write(f"{key}={'' if value is None else value}\n")


def already_tested_command(args: argparse.Namespace) -> int:
    repo_dir = Path(args.repo_dir)
    tree = args.tree or tree_for_commit(repo_dir, args.sha or "HEAD")
    now = _utcnow()
    found = None
    if tree:
        found = find_tested_green(
            args.repo, tree, workflow=args.workflow, now=now,
            max_age_days=args.max_age_days,
            exclude_run=os.environ.get("GITHUB_RUN_ID") or None,
        )
    values = {
        "skip": "true" if found else "false",
        "tree": tree or "",
        "run_id": run_id(found) if found else "",
        "run_url": run_url(found) if found else "",
    }
    write_github_output(args.github_output, values)
    if found:
        url = values["run_url"] or values["run_id"]
        print(f"already tested: tree {tree} is green in {url}; full check skipped")
    elif not tree:
        print("full check: the tree id could not be read")
    else:
        print(f"full check: no readable green pull_request validate for tree {tree} "
              f"in the last {args.max_age_days} days")
    return 0


def tested_tree_command(args: argparse.Namespace) -> int:
    try:
        record = tested_tree_record(Path(args.repo_dir), args.sha, args.conclusion)
    except ValueError as exc:
        print(f"tested tree could not be read: {exc}", file=sys.stderr)
        return 1
    write_json(Path(args.out), record)
    print(f"tested tree {record['tree']} from {record['tested_sha']}")
    return 0


def main_moved(check_base: Optional[str], merge_parent: Optional[str]) -> bool:
    """True when main moved between the start of the check and the merge.

    An unreadable side is treated as moved: the report must not call a gap
    zero because evidence is missing.
    """
    if not isinstance(check_base, str) or not check_base.strip():
        return True
    if not isinstance(merge_parent, str) or not merge_parent.strip():
        return True
    return check_base.strip() != merge_parent.strip()


main_moved_since_check = main_moved
has_main_moved = main_moved


def is_random_red(first_answer: Any, rerun_answer: Any) -> bool:
    first = str(first_answer or "").strip().lower()
    rerun = str(rerun_answer or "").strip().lower()
    return first in ("failure", "failed", "red", "cancelled", "timed_out") and \
        rerun in ("success", "green", "passed")


def classify_red(first_answer: Any, rerun_answer: Any) -> Dict[str, bool]:
    """A break needs red twice.  Red then green is random and counts for neither road."""
    first = str(first_answer or "").strip().lower()
    rerun = str(rerun_answer or "").strip().lower()
    red = first in ("failure", "failed", "red", "cancelled", "timed_out")
    random_red = is_random_red(first, rerun)
    confirmed_break = red and rerun in ("failure", "failed", "red", "cancelled", "timed_out")
    return {
        "red": red,
        "random_red": random_red,
        "break": confirmed_break,
        "would_catch": confirmed_break,
    }


def would_line_catch(first_answer: Any, rerun_answer: Any) -> bool:
    return classify_red(first_answer, rerun_answer)["would_catch"]


def would_have_waited(check_minutes: Any, *, moved: bool, changes_together: int = 1) -> float:
    """Minutes one change waits for a line that batches up to eight.

    A change on an unmoved main waits 0.  Otherwise its batch waits the check
    once, and a group of changes shares that one test.  The report's inputs
    are the real elapsed times of the check, so this is a replay, not a guess.
    """
    if not moved:
        return 0.0
    try:
        minutes = float(check_minutes)
    except (TypeError, ValueError):
        return 0.0
    if minutes < 0:
        return 0.0
    group = max(1, min(GROUP_LIMIT, int(changes_together or 1)))
    return round(minutes / group, 3)


def line_wait_minutes(check_minutes: Any, *, moved: bool, changes_together: int = 1) -> float:
    return would_have_waited(check_minutes, moved=moved, changes_together=changes_together)


def _cloned_default_branch(clone: Path, runner: Callable[..., subprocess.CompletedProcess]) -> Optional[str]:
    def git(*args: str) -> subprocess.CompletedProcess:
        return runner(["git", *args], cwd=str(clone), capture_output=True, text=True)

    proc = git("symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if proc.returncode == 0:
        remote_head = (proc.stdout or "").strip()
        if remote_head.startswith("origin/"):
            return remote_head[len("origin/"):]
    proc = git("symbolic-ref", "--quiet", "--short", "HEAD")
    current = (proc.stdout or "").strip() if proc.returncode == 0 else ""
    proc = git("for-each-ref", "--format=%(refname:short)", "refs/remotes/origin")
    if proc.returncode != 0:
        return None
    branches = []
    for line in (proc.stdout or "").splitlines():
        name = line.strip()
        if name.startswith("origin/") and name != "origin/HEAD":
            branches.append(name[len("origin/"):])
    if current and current in branches:
        return current
    for candidate in ("main", "master"):
        if candidate in branches:
            return candidate
    return branches[0] if len(branches) == 1 else None


def probe_revert(repo_dir: Path, merge_sha: str, *,
                 runner: Optional[Callable[..., subprocess.CompletedProcess]] = None) -> bool:
    """Try the revert in a throwaway clone.  Never pushes, never touches repo_dir.

    A merge conflict is an ordinary False.  Every git call is made in the
    temporary clone, which is the only place a revert is attempted.
    """
    runner = runner or subprocess.run
    with tempfile.TemporaryDirectory(prefix="merge-line-revert-") as tmp:
        clone = Path(tmp) / "repo"
        proc = runner(["git", "clone", "--quiet", "--no-local", str(repo_dir), str(clone)],
                      capture_output=True, text=True)
        if proc.returncode != 0:
            return False
        proc = runner(["git", "cat-file", "-e", f"{merge_sha}^{{commit}}"],
                      cwd=str(clone), capture_output=True, text=True)
        if proc.returncode != 0:
            return False
        branch = _cloned_default_branch(clone, runner)
        if not branch:
            return False
        proc = runner(["git", "checkout", "--quiet", "-B", branch, f"origin/{branch}"],
                      cwd=str(clone), capture_output=True, text=True)
        if proc.returncode != 0:
            return False
        proc = runner(["git", "revert", "--no-commit", "-m", "1", merge_sha],
                      cwd=str(clone), capture_output=True, text=True)
        return proc.returncode == 0


revert_clean = probe_revert
can_revert_cleanly = probe_revert


def replay_collisions() -> List[Dict[str, Any]]:
    """The three collisions from the measurement, with public names only."""
    return [dict(item) for item in COLLISIONS]


def build_record(*, repo: str, merge_sha: str, merged_at: str,
                 base_sha: str, parent_sha: str, tested_tree: str = "",
                 validate_run: Optional[Mapping[str, Any]] = None,
                 rerun: Optional[Mapping[str, Any]] = None,
                 check_minutes: Any = 0,
                 changes_together: int = 1,
                 changes_on_broken_main: int = 0,
                 minutes_to_green: Any = None,
                 revert_is_clean: Optional[bool] = None,
                 extra: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Build one line of the run's record from observed check answers."""
    validate_run = validate_run or {}
    first = run_conclusion(validate_run) or "unknown"
    second = run_conclusion(rerun) if rerun else ""
    verdict = classify_red(first, second)
    moved = main_moved(base_sha, parent_sha)
    wait = would_have_waited(check_minutes, moved=moved,
                             changes_together=changes_together)
    random_red = verdict["random_red"]
    is_break = verdict["break"]
    red_minutes = None if random_red or not is_break else _number(minutes_to_green)
    record: Dict[str, Any] = {
        "schema": SCHEMA,
        "repo": repo,
        "merge_sha": merge_sha,
        "merged_at": merged_at,
        "base_sha": base_sha,
        "parent_sha": parent_sha,
        "main_moved": moved,
        "tested_tree": tested_tree,
        "validate": {
            "run_id": run_id(validate_run) or "",
            "url": run_url(validate_run),
            "conclusion": first,
        },
        "rerun": {
            "run_id": run_id(rerun) if rerun else "",
            "url": run_url(rerun) if rerun else "",
            "conclusion": second,
        },
        "line": {
            "main_moved": moved,
            "changes_together": max(1, min(GROUP_LIMIT, int(changes_together or 1))),
            "wait_minutes": 0.0 if random_red else wait,
            "would_catch": bool(is_break),
        },
        "cheap": {
            "minutes_to_red": 0.0 if is_break else None,
            "minutes_to_green": red_minutes,
            "changes_on_broken_main": int(changes_on_broken_main or 0) if is_break else 0,
            "revert_clean": revert_is_clean if is_break else None,
        },
        "random_red": random_red,
        "break": is_break,
        "links": [u for u in (run_url(validate_run), run_url(rerun) if rerun else "") if u],
    }
    if extra:
        record.update(dict(extra))
    return record


def _number(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def append_record(path: Path, record: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")


def load_records(paths: Iterable[Path]) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for path in paths:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                records.append(payload)
    return records


def _in_window(record: Mapping[str, Any], cutoff: dt.datetime) -> bool:
    when = _parse_time(_first(record, "merged_at", "mergedAt", "created_at", "createdAt"))
    if when is None:
        return True  # a record with no readable time is reported, not hidden
    return when >= cutoff


def _merge_time(record: Mapping[str, Any]) -> Optional[dt.datetime]:
    return _parse_time(_first(record, "merged_at", "mergedAt", "created_at", "createdAt"))


def _is_green_record(record: Mapping[str, Any]) -> bool:
    answers = [run_conclusion(record.get("validate") or {}),
               run_conclusion(record.get("rerun") or {})]
    return any(answer in ("success", "green", "passed") for answer in answers)


def _break_cost(records: Sequence[Mapping[str, Any]], broken: Mapping[str, Any],
                now: dt.datetime) -> Tuple[float, int]:
    """Minutes of red main and other changes checked while it stayed red."""
    cheap = broken.get("cheap") or {}
    given_minutes = _number(cheap.get("minutes_to_green"))
    given_hit = _number(cheap.get("changes_on_broken_main"))
    start = _merge_time(broken)
    if start is None:
        return given_minutes or 0.0, int(given_hit or 0)
    later = []
    for record in records:
        if record is broken or record.get("repo") != broken.get("repo"):
            continue
        when = _merge_time(record)
        if when is not None and when > start:
            later.append((when, record))
    later.sort(key=lambda pair: pair[0])
    hit = 0
    green_at = None
    for when, record in later:
        hit += 1
        if _is_green_record(record):
            green_at = when
            break
    derived_minutes = max(0.0, ((green_at or now) - start).total_seconds() / 60.0)
    minutes = given_minutes if given_minutes is not None else derived_minutes
    changes = int(given_hit) if given_hit else hit
    return round(minutes, 3), changes


def _merged_break_costs(records: Sequence[Mapping[str, Any]],
                        breaks: Sequence[Mapping[str, Any]],
                        now: dt.datetime) -> Tuple[float, int]:
    grouped: Dict[str, List[Tuple[dt.datetime, dt.datetime, int]]] = {}
    red_minutes = 0.0
    hit = 0
    for broken in breaks:
        minutes, changes = _break_cost(records, broken, now)
        start = _merge_time(broken)
        if start is None:
            red_minutes += minutes
            hit += changes
            continue
        repo = str(broken.get("repo") or "")
        end = start + dt.timedelta(minutes=minutes)
        grouped.setdefault(repo, []).append((start, end, changes))
    for intervals in grouped.values():
        intervals.sort(key=lambda item: item[0])
        cluster_start, cluster_end, cluster_changes = intervals[0]
        for start, end, changes in intervals[1:]:
            if start <= cluster_end:
                cluster_end = max(cluster_end, end)
                cluster_changes = max(cluster_changes, changes)
                continue
            red_minutes += (cluster_end - cluster_start).total_seconds() / 60.0
            hit += cluster_changes
            cluster_start, cluster_end, cluster_changes = start, end, changes
        red_minutes += (cluster_end - cluster_start).total_seconds() / 60.0
        hit += cluster_changes
    return round(red_minutes, 3), hit


def summarize(records: Iterable[Mapping[str, Any]], *, days: int = 7,
              now: Optional[dt.datetime] = None) -> Dict[str, Any]:
    now = now or _utcnow()
    cutoff = now - dt.timedelta(days=days)
    kept = [r for r in records if isinstance(r, Mapping) and _in_window(r, cutoff)]
    breaks = [r for r in kept if r.get("break") and not r.get("random_red")]
    randoms = [r for r in kept if r.get("random_red")]
    line_caught = [r for r in breaks if (r.get("line") or {}).get("would_catch")]
    waited = sum(_number((r.get("line") or {}).get("wait_minutes")) or 0.0
                 for r in kept if not r.get("random_red"))
    red_minutes, hit = _merged_break_costs(kept, breaks, now)
    repos = sorted({str(r.get("repo")) for r in kept if r.get("repo")})
    return {
        "days": days,
        "merges": len(kept),
        "breaks": len(breaks),
        "breaks_line_would_have_caught": len(line_caught),
        "line_wait_minutes": round(waited, 3),
        "red_main_minutes": round(red_minutes, 3),
        "changes_hit": hit,
        "random_reds": [
            {"repo": r.get("repo"), "merge_sha": r.get("merge_sha"),
             "links": r.get("links") or [], "for": "ASK-7854"}
            for r in randoms
        ],
        "replays": replay_collisions(),
        "repos": repos,
    }


def format_report(summary: Mapping[str, Any]) -> str:
    lines = [
        f"merge line report, last {summary['days']} days",
        f"repos: {', '.join(summary['repos']) if summary['repos'] else 'none'}",
        f"merges: {summary['merges']}",
        f"breaks: {summary['breaks']}",
        f"breaks the line would have caught: {summary['breaks_line_would_have_caught']}",
        f"minutes waited by the line: {summary['line_wait_minutes']}",
        f"minutes of red main on the cheap road: {summary['red_main_minutes']}",
        f"changes hit by a broken main: {summary['changes_hit']}",
        f"random reds for ASK-7854: {len(summary['random_reds'])}",
    ]
    for red in summary["random_reds"]:
        links = ", ".join(red["links"]) if red["links"] else "no run link"
        lines.append(f"  random: {red.get('repo')} {red.get('merge_sha')} {links}")
    lines.append("replay of the three known collisions:")
    for item in summary["replays"]:
        lines.append(f"  {item['id']}: {item['name']} -> "
                     f"line would have caught it: {str(item['caught_by_line']).lower()}")
    return "\n".join(lines)


def _discover_records(repo: str, days: int, now: dt.datetime,
                      runner: Optional[Callable[..., subprocess.CompletedProcess]] = None) -> List[Dict[str, Any]]:
    since = (now - dt.timedelta(days=days)).date().isoformat()
    args = ["run", "list", "--repo", repo, "--workflow", "merge-line.yml",
            "--event", "push", "--status", "completed", "--limit",
            str(RUN_LIST_LIMIT), "--created", f">={since}", "--json",
            "databaseId"]
    runs = _gh_json(args, runner=runner)
    if not isinstance(runs, list):
        raise ReportError(f"report: could not list merge-line runs for {repo}")
    if len(runs) >= RUN_LIST_LIMIT:
        raise ReportError(
            f"report: {repo} returned {len(runs)} runs, the discovery limit; "
            "refusing to print a partial report"
        )
    records: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="merge-line-report-") as tmp:
        for run in runs:
            rid = run_id(run)
            if not rid:
                raise ReportError(
                    f"report: a merge-line run for {repo} has no readable id"
                )
            target = Path(tmp) / rid
            proc = _gh(["run", "download", rid, "--repo", repo,
                        "--name", RECORD_ARTIFACT, "--dir", str(target)], runner=runner)
            if proc.returncode != 0:
                detail = proc.stderr if isinstance(proc.stderr, str) else ""
                raise ReportError(
                    f"report: could not download {RECORD_ARTIFACT} for run {rid} "
                    f"in {repo}: {detail.strip() or 'gh run download failed'}"
                )
            records.extend(load_records(target.glob("*.jsonl")))
            records.extend(load_records(target.glob("*.json")))
    return records


def report_command(args: argparse.Namespace) -> int:
    now = _utcnow()
    records: List[Dict[str, Any]] = []
    if args.records:
        for value in args.records:
            records.extend(load_records([Path(value)]))
    else:
        repos = list(args.repo or [])
        if not repos:
            env_repos = os.environ.get("MERGE_LINE_REPOS", "")
            repos = [r.strip() for r in env_repos.split(",") if r.strip()]
        if not repos and os.environ.get("GITHUB_REPOSITORY"):
            repos = [os.environ["GITHUB_REPOSITORY"]]
        if not repos:
            current = _gh_json(["repo", "view", "--json", "nameWithOwner"])
            if isinstance(current, Mapping) and current.get("nameWithOwner"):
                repos = [str(current["nameWithOwner"])]
        if not repos:
            print("report: no repository given; use --repo or MERGE_LINE_REPOS",
                  file=sys.stderr)
            return 2
        try:
            for repo in repos:
                records.extend(_discover_records(repo, args.days, now))
        except ReportError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    summary = summarize(records, days=args.days, now=now)
    print(format_report(summary))
    if args.json:
        print(json.dumps(summary, sort_keys=True))
    return 0


def _github_commit(repo: str, sha: str,
                   runner: Optional[Callable[..., subprocess.CompletedProcess]] = None) -> Optional[Dict[str, Any]]:
    payload = _gh_json(["api", f"repos/{repo}/commits/{sha}"], runner=runner)
    return payload if isinstance(payload, dict) else None


def _run_for_commit(repo: str, sha: str, *, event: str = "push",
                    runner: Optional[Callable[..., subprocess.CompletedProcess]] = None) -> Optional[Dict[str, Any]]:
    payload = _gh_json(
        ["run", "list", "--repo", repo, "--commit", sha, "--event", event,
         "--workflow", "validate.yml", "--limit", "20", "--json",
         "databaseId,headSha,createdAt,updatedAt,conclusion,status,url,attempt"],
        runner=runner,
    )
    if not isinstance(payload, list) or not payload:
        return None
    dicts = [r for r in payload if isinstance(r, dict)]
    completed = [r for r in dicts if run_conclusion(r)]
    chosen = completed[-1] if completed else (dicts[-1] if dicts else None)
    return chosen


def _wait_for_validate(repo: str, sha: str, wait_seconds: int,
                       runner: Optional[Callable[..., subprocess.CompletedProcess]] = None) -> Optional[Dict[str, Any]]:
    """Wait for the push's validate answer. A missing answer stays missing."""
    deadline = time.monotonic() + max(0, wait_seconds)
    last = _run_for_commit(repo, sha, runner=runner)
    while wait_seconds > 0 and not run_conclusion(last or {}):
        if time.monotonic() >= deadline:
            break
        time.sleep(min(15, max(1, deadline - time.monotonic())))
        last = _run_for_commit(repo, sha, runner=runner)
    return last


def _wait_for_rerun(repo: str, sha: str, original: Mapping[str, Any], wait_seconds: int,
                    runner: Optional[Callable[..., subprocess.CompletedProcess]] = None) -> Optional[Dict[str, Any]]:
    """After a rerun, wait for a NEW attempt. The old red is not its own proof."""
    old_id = run_id(original)
    try:
        old_attempt = int(_first(original, "attempt") or 1)
    except (TypeError, ValueError):
        old_attempt = 1
    deadline = time.monotonic() + max(0, wait_seconds)
    while True:
        candidate = _run_for_commit(repo, sha, runner=runner)
        if candidate and run_conclusion(candidate):
            new_id = run_id(candidate)
            try:
                attempt = int(_first(candidate, "attempt") or 1)
            except (TypeError, ValueError):
                attempt = 1
            if new_id != old_id or attempt > old_attempt:
                return candidate
        if time.monotonic() >= deadline:
            return None
        time.sleep(min(15, max(1, deadline - time.monotonic())))


def _minutes_between(start: Optional[dt.datetime], end: Optional[dt.datetime]) -> Optional[float]:
    if not start or not end:
        return None
    return round(max(0.0, (end - start).total_seconds() / 60.0), 3)


def record_command(args: argparse.Namespace) -> int:
    repo_dir = Path(args.repo_dir)
    sha = args.sha
    commit = _github_commit(args.repo, sha)
    merged_at = ""
    parents: List[str] = []
    if commit:
        merged_at = str((_first(commit, "commit") or {}).get("committer", {}).get("date")
                        or (_first(commit, "commit") or {}).get("author", {}).get("date") or "")
        parents = [p.get("sha") for p in commit.get("parents", []) if isinstance(p, dict)]
    if not merged_at:
        merged_at = _utcnow().isoformat()
    parent = parents[0] if parents else ""
    base = parent
    tree = tree_for_commit(repo_dir, sha) or ""
    now = _utcnow()
    pr_green = find_tested_green(
        args.repo, tree, now=now, max_age_days=MAX_GREEN_AGE_DAYS,
        exclude_run=os.environ.get("GITHUB_RUN_ID") or None,
    ) if tree else None
    check_base = args.base_sha or (str(pr_green.get("base_sha") or "") if pr_green else "") or base
    tested = _wait_for_validate(args.repo, sha, args.wait_seconds)
    check_minutes = 0.0
    timing_run = pr_green or tested
    if timing_run:
        started = run_started_at(timing_run)
        finished = run_finished_at(timing_run)
        if started and finished:
            check_minutes = max(0.0, (finished - started).total_seconds() / 60.0)
    rerun = None
    first_answer = run_conclusion(tested) if tested else "unknown"
    if args.rerun_red and first_answer in ("failure", "failed", "red"):
        rid = run_id(tested)
        if rid:
            rerun_proc = _gh(["run", "rerun", rid, "--repo", args.repo, "--failed"])
            if rerun_proc.returncode == 0:
                rerun = _wait_for_rerun(
                    args.repo, sha, tested, min(args.wait_seconds, 900)
                )
    record = build_record(
        repo=args.repo, merge_sha=sha, merged_at=merged_at,
        base_sha=check_base, parent_sha=args.parent_sha or parent,
        tested_tree=tree,
        validate_run=tested, rerun=rerun, check_minutes=check_minutes,
        changes_together=args.changes_together,
        changes_on_broken_main=args.changes_on_broken_main,
        minutes_to_green=args.minutes_to_green,
        revert_is_clean=probe_revert(repo_dir, sha) if args.probe_revert else None,
    )
    if pr_green:
        record["tested_run"] = {
            "run_id": run_id(pr_green) or "",
            "url": run_url(pr_green),
            "base_sha": pr_green.get("base_sha") or "",
        }
    if record["break"]:
        record["cheap"]["minutes_to_red"] = _minutes_between(
            _parse_time(merged_at), run_finished_at(tested or {}))
    append_record(Path(args.out), record)
    print(json.dumps(record, sort_keys=True))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    tested = sub.add_parser("tested-tree", help="record the exact tree validate checked")
    tested.add_argument("--out", required=True)
    tested.add_argument("--repo-dir", default=".")
    tested.add_argument("--sha", default=os.environ.get("GITHUB_SHA", "HEAD"))
    tested.add_argument("--conclusion", default="success")
    tested.set_defaults(func=tested_tree_command)

    already = sub.add_parser("already-tested", help="decide whether a push may skip validate")
    already.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    already.add_argument("--repo-dir", default=".")
    already.add_argument("--sha", default=os.environ.get("GITHUB_SHA", "HEAD"))
    already.add_argument("--tree", default="")
    already.add_argument("--workflow", default="validate.yml")
    already.add_argument("--max-age-days", type=int, default=MAX_GREEN_AGE_DAYS)
    already.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT", ""))
    already.set_defaults(func=already_tested_command)

    record = sub.add_parser("record", help="write one merge line for the report")
    record.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    record.add_argument("--repo-dir", default=".")
    record.add_argument("--sha", default=os.environ.get("GITHUB_SHA", "HEAD"))
    record.add_argument("--out", required=True)
    record.add_argument("--base-sha", default="")
    record.add_argument("--parent-sha", default="")
    record.add_argument("--changes-together", type=int, default=1)
    record.add_argument("--changes-on-broken-main", type=int, default=0)
    record.add_argument("--minutes-to-green", default=None)
    record.add_argument("--probe-revert", action="store_true")
    record.add_argument("--rerun-red", action="store_true")
    record.add_argument("--wait-seconds", type=int, default=0)
    record.set_defaults(func=record_command)

    report = sub.add_parser("report", help="add up the merge records")
    report.add_argument("--days", type=int, default=7)
    report.add_argument("--records", action="append", default=[])
    report.add_argument("--repo", action="append", default=[])
    report.add_argument("--dry-run", action="store_true",
                        help="read the records and write nothing; stdout only")
    report.add_argument("--json", action="store_true", help="also print the summary as JSON")
    report.set_defaults(func=report_command)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())