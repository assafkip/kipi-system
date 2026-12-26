import json
import os
import runpy
import subprocess
import sys
from pathlib import Path
import pytest
SCRIPT = Path(__file__).resolve().with_name("ticket-cost-report.py")
sys.dont_write_bytecode = True
MAX = runpy.run_path(str(SCRIPT.with_name("change-size.py")))["PR_MAX_LINES"]
APPROVE = "VERDICT: APPROVE\n\nFINDINGS:\nEND FINDINGS\n"
NITS = APPROVE.replace("APPROVE", "APPROVE WITH NITS").replace("\nEND", "\nminor|x|a.py:1\nEND")
REFUSE = "VERDICT: REQUEST CHANGES\n\nFINDINGS:\nmajor|x|a.py:1\nEND FINDINGS\n"
GH = ("#!/usr/bin/env python3\nimport json\nimport os\nimport sys\n"
      "d = json.loads(os.environ['GH_FIXTURE'])\nsys.stdout.write(json.dumps(d['payload']))\n"
      "sys.stderr.write(d.get('stderr', ''))\nsys.exit(d.get('exit', 0))\n")


def node(n, lines=1, state="MERGED", created="2026-07-03T00:00:00Z", files=(), raw=None):
    additions, deletions = raw if raw is not None else (lines, 0)
    return {"number": n, "state": state, "createdAt": created, "additions": additions,
            "deletions": deletions, "files": {"nodes": list(files)}}


def file(path, additions, deletions=0, change="MODIFIED"):
    return {"path": path, "additions": additions, "deletions": deletions, "changeType": change}


def read(pr, stamp, head, text=APPROVE, issue="ASK-1", where="main"):
    return where, {"slug": "acme/widget", "pr": pr, "issue": issue, "head": head,
                   "review": f"acme_widget__pr-{pr}-{stamp}.md", "branch": "work"}, text


def report(tmp_path, prs, reads, extra=None, noise=None, gh_exit=0, gh_stderr="", ledger=True):
    reviews = tmp_path / "reviews"
    (reviews / "codex").mkdir(parents=True)
    rows = {"main": list((extra or {}).get("main", [])), "codex": list((extra or {}).get("codex", []))}
    for where, row, text in reads:
        rows[where].append(json.dumps(row))
        if text is not None:
            folder = reviews / ("" if where == "main" else "codex")
            (folder / row["review"]).write_text(text)
    for name, text in (noise or {}).items():
        (reviews / name).write_text(text)
    if ledger:
        (reviews / ".work-rounds.jsonl").write_text("".join(f"{line}\n" for line in rows["main"]))
    (reviews / "codex" / ".work-rounds.jsonl").write_text(
        "".join(line + "\n" for line in rows["codex"]))
    payload = {"data":{"repository":{"registry":{"id":"r"},**{f"p{n}":pr for n,pr in prs.items()}}}}
    stub = tmp_path / "bin" / "gh"
    stub.parent.mkdir()
    stub.write_text(GH)
    stub.chmod(0o755)
    env = dict(os.environ, HOME=str(tmp_path), PATH=f"{stub.parent}:{os.environ['PATH']}",
               GH_FIXTURE=json.dumps({"payload": payload, "exit": gh_exit, "stderr": gh_stderr}))
    return subprocess.run([sys.executable, str(SCRIPT), "--reviews-dir", str(reviews)],
                          capture_output=True, text=True, env=env)


n, f, r = node, file, read
B_FILES = [f(".prd-os/x", 100), f("gone.py", 5, 5, "DELETED"), f("q-system/foo.py", 1)]
CASES = [
    ({1: n(1, 10), 2: n(2, 20), 3: n(3, MAX + 1)}, [
        r(1, "20260701-120000", "h1", REFUSE), r(1, "20260701-130000", "h2"),
        r(2, "20260701-123000", "h3", NITS), r(3, "20260701-120000", "h4", issue="ASK-2")], {}, (
        "ASK-1 rounds=3 first read=no", "ASK-2 rounds=1 first read=yes",
        "tickets: small 1, first read yes 0% (0/1), median rounds 3",
        "PRs: small 2, first read yes 50% (1/2), median rounds 1.5",
        "big 1, first read yes 100% (1/1), median rounds 1")),
    ({1: n(1, files=B_FILES, raw=(MAX + 105, 5)), 2: n(2, files=B_FILES, raw=(MAX + 106, 5)), 3: n(3)},
     [r(1, "20260701-120000", "h1"), r(2, "20260701-120000", "h2", issue="ASK-2"),
      r(3, "20260701-120000", "h3", issue="")], {}, (
        f"acme/widget#1 lines={MAX} ", f"acme/widget#2 lines={MAX + 1} ",
        "tickets: small 1, first read yes 100% (1/1), median rounds 1",
        "big 1, first read yes 100% (1/1), median rounds 1", "no ticket: acme/widget#3")),
    ({1: n(1)}, [r(1, "20260701-120000", "h1"), r(1, "20260701-120100", "h1", REFUSE, where="codex")], {}, (
        "ASK-1 rounds=1 first read=no", "totals: 2 reads, 1 PRs, 1 tickets")),
    ({1: n(1)}, [r(1, "20260701-120000", "h1")], {"extra": {"main": ['{"struck":"abc"}']},
      "noise": {"verdict.json": '{"carried_from": 1}', "acme_widget__pr-1.refused.json": "{}",
                "acme_widget__pr-1-20260701-120000.md.no-verdict": "old"}}, (
        "totals: 1 reads, 1 PRs, 1 tickets", "unreadable records: 0")),
    ({1: n(1), 2: None, 3: n(3, 5)}, [
        r(1, "20260701-120000", "h1", None), r(2, "20260701-120000", "h2", issue="ASK-2"),
        r(3, "20260701-120000", "h3", issue="ASK-3")],
     {"extra": {"main": ["not json"]}, "gh_exit": 1, "gh_stderr": "partial answer"}, (
         ".work-rounds.jsonl:1: unreadable ledger row",
         "acme_widget__pr-1-20260701-120000.md: missing file or empty verdict",
         "size acme/widget#2: pull request not found", "unreadable records: 3",
         "left out: 2 ticket(s) unread size or unknown first read", "acme/widget#2 lines=unknown")),
    ({1: n(1, state="OPEN"), 2: n(2, created="2026-07-01T00:00:00Z"), 3: n(3)}, [
        r(1, "20260702-120000", "h1"), r(2, "20260702-130000", "h2", issue="ASK-2"),
        r(3, "20260702-140000", "h3", issue="ASK-3")], {}, (
        "left out: 0 ticket(s) unread size or unknown first read", "left out: 1 ticket(s) open PR",
        "left out: 1 ticket(s) created before the first stamp in the main ledger")),
    ({}, [], {"ledger": False}, ("no ledger",)),
]


@pytest.mark.parametrize("prs, reads, kwargs, expected", CASES)
def test_report_cases(tmp_path, prs, reads, kwargs, expected):
    done = report(tmp_path, prs, reads, **kwargs)
    assert done.returncode == (1 if kwargs.get("ledger") is False else 0), done.stderr
    for wanted in expected:
        assert wanted in done.stdout + done.stderr, (wanted, done.stderr)