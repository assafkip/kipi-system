#!/usr/bin/env python3
"""test_cap_ladder.py: every cap moves on, ends on a decision, or waits on a named event (ASK-3824).

Drives cap-ladder.py against a fixture world: a real attempts ledger in a temp
dir (written only through attempts-ledger.py, as in production), and fakes for
gh, linear-sync.py, the Linear writes, fable-escalate.py, the DoR drafter and the
process table. No live path is touched: every seam is set, and the script
refuses to run under pytest without CAP_LADDER_STATE.

Founder, 2026-11-08: "What's the point of timed retries? What's gonna change in
seven, fourteen or 28 days?" and "but what happens if nothing changed? the
ticket just stays?" So the cases below pin both answers: an unchanged held
ticket never re-enters by age, and every capped ticket either climbs, ends on a
recorded decision, or waits on an event the report names.

RED ON MAIN: point CAP_LADDER_TEST_ROOT at a main tree's scripts dir. The mutant
at the end proves the core assertion can fail.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

SCRIPTS = Path(os.environ.get("CAP_LADDER_TEST_ROOT") or Path(__file__).resolve().parent.parent)
LADDER = SCRIPTS / "cap-ladder.py"
LEDGER = SCRIPTS / "attempts-ledger.py"
STEP0_GROUND = SCRIPTS.parent.parent.parent / "plugins/kipi-core/skills/improve/scripts/improve_ground.py"


def write_ladder_copy(path: Path, text: str) -> None:
    # cap-ladder.py loads linear_registry.py from beside itself at import (ASK-458).
    # A copy written alone into a temp dir died on that import, so the mutant
    # and control cases judged a crash, not the mutation, and CI failed on #1040.
    path.write_text(text)
    shutil.copy(SCRIPTS / "linear_registry.py", path.parent / "linear_registry.py")
    # ASK-7786: and merge-survival.py, the cap-rate counter it loads the same way.
    shutil.copy(SCRIPTS / "merge-survival.py", path.parent / "merge-survival.py")
    # ASK-3866: and approved_waits.py (with the ci-redrive.py slot rule it imports), which
    # main() asks for every capped PR before a rung. road-08b: review-rounds.py, which
    # the counted-round and unread-head reads load from beside the ladder.
    # ASK-3829: pr-owner.py, whose pause_file() main() asks for every repository.
    for name in ("approved_waits.py", "ci-redrive.py", "review-rounds.py", "cap_states.py", "pr-owner.py"):
        shutil.copy(SCRIPTS / name, path.parent / name)
    shutil.copy(SCRIPTS.parent / "cap-states.json", path.parent / "cap-states.json")
FAILS: list = []


def check(name: str, ok: bool, detail="") -> None:
    print(("  ok   " if ok else "  FAIL ") + name + ("" if ok else f"\n       {str(detail)[:600]}"))
    if not ok:
        FAILS.append(name)


FAKE_GH = r'''#!/usr/bin/env python3
import json, sys, os
world = os.environ["W"] + "/gh-world.json"
open(os.environ["W"] + "/gh.log", "a").write(json.dumps(sys.argv[1:]) + "\n")
w = json.load(open(world))
a = sys.argv[1:]
slug = a[a.index("-R") + 1] if "-R" in a else ""
if not slug and a[:1] == ["api"]:
    parts = a[1].split("/")
    if len(parts) >= 3 and parts[0] == "repos":
        slug = parts[1] + "/" + parts[2]
def save(): json.dump(w, open(world, "w"))
if a[:2] == ["pr", "list"] and "merged" in a:
    rows = w.get("merged", {}).get(slug, [])                 # ASK-7786 cap-rate denominator
    if "--base" in a:                                         # honoured, so a base filter shows (PR #1324 r1)
        rows = [p for p in rows if p.get("baseRefName", "main") == a[a.index("--base") + 1]]
    print(json.dumps(rows))
elif a[:2] == ["pr", "list"] and "closed" in a:            # ASK-7787: a closed PR's head on a branch
    b = a[a.index("--head") + 1] if "--head" in a else None
    q = a[a.index("--search") + 1] if "--search" in a else None
    if q is not None and w.get("closed_list_fails"):       # ASK-7814: the ticket-wide sha search
        sys.stderr.write("HTTP 502: Bad Gateway\n"); sys.exit(1)
    if w.get("closed_list_garbage"):                       # ASK-7814: rc 0 with a truncated body
        print("[{\"number\": 13"); sys.exit(0)
    rows = [p for p in w.get(slug, []) if p["state"] != "OPEN" and b in (None, p["headRefName"])]
    if q is not None:                                      # GitHub's search by commit sha
        rows = [p for p in rows if p.get("headRefOid") == q and not w.get("search_misses", {}).get(str(p["number"]))]
    rows.sort(key=lambda p: -int(p["number"]))            # gh lists the newest first
    print(json.dumps(rows[:int(a[a.index("--limit") + 1])] if "--limit" in a else rows))
elif a[:2] == ["pr", "list"]:
    print(json.dumps([p for p in w.get(slug, []) if p["state"] == "OPEN"]))
elif a[:2] == ["pr", "checks"]:
    print(json.dumps(w.get("required_checks", [])))
elif a[:2] == ["pr", "view"]:
    p = [p for p in w.get(slug, []) if str(p["number"]) == a[2]]
    if "--json" in a:
        fields = a[a.index("--json") + 1].split(",")
        if fields == ["headRefOid"]:
            if w.get("head_view_fails") or w.get("head_fault"):
                sys.stderr.write("HTTP 502: Bad Gateway\n"); sys.exit(1)
            row = p[0] if p else {}
            head = w.get("live_heads", {}).get(str(a[2]), row.get("headRefOid") or "")
            if w.get("head_view_empty"):
                head = ""
            print(json.dumps({"headRefOid": head}) if "--jq" not in a else head)
        elif fields == ["comments"]:
            print(json.dumps({"comments": w.get("comments", [])}))
        elif fields == ["headRefName", "title"]:               # ASK-8339: whose PR is it
            print(json.dumps({k: (p[0] if p else {}).get(k) for k in fields}))
        elif set(fields) == {"number", "state", "headRefName", "headRefOid"}:
            row = p[0] if p else {}
            print(json.dumps({k: row.get(k) for k in fields}))
        else:
            print(p[0]["state"] if p else "CLOSED")
    else:
        print(p[0]["state"] if p else "CLOSED")
    if w.get("drop_linear_at_head_read"):
        try:
            os.remove(os.environ["CAP_LADDER_LINEAR_FIXTURE"])
        except OSError:
            pass
elif a[:2] == ["pr", "reopen"]:
    if w.get("reopen_fails"):
        sys.stderr.write("HTTP 502: Bad Gateway\n"); sys.exit(1)
    for p in w.get(slug, []):
        if str(p["number"]) == a[2]:
            p["state"] = "OPEN"
    save()
elif a[:2] == ["pr", "close"]:
    if w.get("close_fails"):
        sys.stderr.write("HTTP 502: Bad Gateway\n"); sys.exit(1)
    for p in w.get(slug, []):
        if str(p["number"]) == a[2]:
            p["state"] = "CLOSED"
    save()
elif a[:1] == ["api"]:
    path, jq = a[1], a[-1]
    if path.endswith("/commits/main"):
        print(w.get("main_sha", "m1"))
    elif "/git/ref/heads/" in path:                           # the branch at close time
        if w.get("ref_read_fails"):
            sys.stderr.write("HTTP 502: Bad Gateway\n"); sys.exit(1)
        branch = path.split("/git/ref/heads/", 1)[1]
        if branch in w.get("branch_heads", {}):
            print(w["branch_heads"][branch])
        else:
            row = next((p for p in w.get(slug, []) if p.get("headRefName") == branch
                        and p.get("state") == "OPEN"), None)
            head = (w.get("live_heads", {}).get(str((row or {}).get("number")),
                    (row or {}).get("headRefOid") or "") if row else "")
            if head:
                print(head)
            else:
                sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
    elif "/git/matching-refs/heads/" in path:                 # a ticket's lane branches (ASK-7814)
        if w.get("refs_fail"):
            sys.stderr.write("HTTP 502: Bad Gateway\n"); sys.exit(1)
        if not jq.startswith(".[]"):                          # the real answer is a list (road-08b dry run)
            sys.stderr.write("expected an object but got: array ([])\n"); sys.exit(1)
        pre = path.split("/git/matching-refs/heads/", 1)[1]
        names = set(w.get("branch_heads", {})) | set(w.get("branches", {})) | set(w.get("lane_refs", []))
        print("\n".join("refs/heads/" + n for n in sorted(names) if n.startswith(pre)))
    elif "/commits/" in path:                                 # a branch head (ASK-7787)
        if w.get("head_fails"):
            sys.stderr.write("HTTP 502: Bad Gateway\n"); sys.exit(1)
        print(w.get("branch_heads", {}).get(path.split("/commits/", 1)[1], ""))
    elif "/contents/" in path:
        f, ref = path.split("/contents/", 1)[1].split("?ref=", 1)
        sha = w.get("contents", {}).get(ref + ":" + f)
        if sha is None:
            sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
        print(sha)
    elif "/compare/main..." in path:
        b = path.split("/compare/main...", 1)[1]
        if "patch" in jq:                                  # ASK-7786: a PR's own diff at a sha
            d = w.get("own_diffs", {}).get(b, [{"f": "q-system/a.py", "p": "@@ -1 +1 @@\n+" + b, "s": b}])
            if d == "fault":
                sys.stderr.write("HTTP 502: Bad Gateway\n"); sys.exit(1)
            print(json.dumps(d)); sys.exit(0)
        if w.get("compare_fails"):
            sys.stderr.write("HTTP 502: Bad Gateway\n"); sys.exit(1)
        branches = w.get("branches", {})
        if b in branches:
            ahead = branches[b]
        else:
            row = next((p for p in w.get(slug, []) if b in (p.get("headRefOid"),
                        w.get("live_heads", {}).get(str(p.get("number"))))), None)
            if row is not None:
                ahead = branches.get(row.get("headRefName"), 0)
            else:
                sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
        print(ahead if jq == ".ahead_by" else json.dumps(w.get("branch_files", [])))
    elif "/compare/" in path:
        print(json.dumps(w.get("changed", [])))
elif a[:2] == ["pr", "create"]:
    if w.get("create_fails"):
        sys.exit(1)
    head = a[a.index("--head") + 1]
    prs = w.setdefault(slug, [])
    n = max([p["number"] for p in prs] + [0]) + 1
    # A HEAD PER CREATED PR (ASK-7774): the rung walk below models a rework between
    # rungs. cap-ladder refuses the next rung on a successor still at the head its rung
    # was taken on; test_cap_ladder_fleet_release.py pins that with an equal head.
    prs.append({"number": n, "headRefName": head, "headRefOid": w.get("create_head") or format(n, "x").rjust(40, "b"), "title": "t",
                "baseRefName": "main", "url": "u/%d" % n, "state": "OPEN"})
    save()
    print("https://github.com/%s/pull/%d" % (slug, n))
'''

# The fake RCA agent: each call pops the next answer queued for its issue, writes
# it as the RCA file and prints the contract JSON. An empty answer is "no RCA".
FAKE_FABLE = r'''#!/usr/bin/env python3
import json, sys, os
W = os.environ["W"]
open(W + "/fable.log", "a").write(json.dumps(sys.argv[1:]) + "\n")
issue = sys.argv[sys.argv.index("--issue") + 1]
lane = os.environ.get("FAKE_FABLE_LANE")    # a lane-mark.py start landing mid-RCA (ASK-4395 round 1)
if lane:
    spec = json.loads(lane)
    open(spec["path"], "w").write(json.dumps(spec["marker"]))
w = json.load(open(W + "/gh-world.json"))
q = w.setdefault("fable", {}).setdefault(issue, [])
text = q.pop(0) if q else "SURFACE: s\nSTRUCTURAL: t\nSTOP: u\nNEXT: do the thing in q-system/x.py\nREFUTE: run y\n"
json.dump(w, open(W + "/gh-world.json", "w"))
if not text:
    print("{}"); sys.exit(0)
n = sum(1 for _ in open(W + "/fable.log"))
p = "%s/rca-%s-%d.md" % (W, issue, n)
open(p, "w").write(text)
print(json.dumps({"rca_path": p}))
'''

FAKE_LOG = r'''#!/usr/bin/env python3
import json, sys, os
open(os.environ["W"] + "/%s.log", "a").write(json.dumps(sys.argv[1:]) + "\n")
'''

FAKE_FLEET_ALERT = r'''#!/usr/bin/env python3
import json, os, sys
open(os.environ["W"] + "/fleet-alert.log", "a").write(json.dumps(sys.argv[1:]) + "\n")
print("alert-to-linear: filed ASK-9000 https://linear.app/ask-consulting/issue/ASK-9000/fleet")
'''

RCA = "SURFACE: s\nSTRUCTURAL: t\nSTOP: u\nNEXT: do the thing in q-system/x.py\nREFUTE: run y\n"
EVIDENCE = "EVIDENCE: gh pr checks 10; every required check passed\n"
CLOSE_ANSWER = RCA + "DECISION: CLOSE\n" + EVIDENCE
SPLIT_ANSWER = (RCA + "DECISION: SPLIT\nSUBTICKET: part one :: one works\n"
                "SUBTICKET: part two :: two works\n")


@contextmanager
def temporary_state_home():
    """Keep direct ladder imports off the caller's live state record.

    Most cases pass make_world()'s fully redirected environment to a subprocess.
    A few import cap-ladder.py in this process instead; those imports resolve
    STATE and RUNS immediately, before such a case could build a fixture world.
    """
    names = ("HOME", "XDG_STATE_HOME")
    old = {name: os.environ.get(name) for name in names}
    with tempfile.TemporaryDirectory() as td:
        os.environ["HOME"] = td
        os.environ["XDG_STATE_HOME"] = td
        try:
            yield Path(td)
        finally:
            for name, value in old.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


def make_world(tmp: Path) -> dict:
    (tmp / "bin").mkdir()
    (tmp / "reviews").mkdir()
    (tmp / "bin/gh").write_text(FAKE_GH)
    (tmp / "bin/fable").write_text(FAKE_FABLE)
    (tmp / "bin/sync").write_text(FAKE_LOG % "sync")
    (tmp / "bin/drafter").write_text(FAKE_LOG % "drafter")
    (tmp / "bin/armer").write_text(FAKE_LOG % "armer")   # never gh: ASK-6802 seam
    (tmp / "bin/fleet-alert").write_text(FAKE_FLEET_ALERT)
    (tmp / "bin/ps").write_text("#!/bin/sh\ncat \"$W/ps.txt\" 2>/dev/null\nexit 0\n")
    # The stand-in for chief's phone gate: records the message, answers like chief's verdict JSON.
    # Mode file "fail" = not delivered, "boom" = exits with no verdict, "nodetail" = delivered but the
    # detail was not saved, "hang" = no answer for 8 s. NEVER a real send.
    (tmp / "bin/notify").write_text(
        "import json, os, sys\n"
        "w = os.environ['W']\n"
        "open(w + '/notify.log', 'a').write(json.dumps(sys.argv[-1]) + '\\n')\n"
        "mode = open(w + '/notify.mode').read().strip() if os.path.exists(w + '/notify.mode') else ''\n"
        "if mode == 'boom':\n    sys.exit(3)\n"
        "if mode == 'hang':\n    import time\n    time.sleep(8)\n"
        "print(json.dumps({'delivered': mode != 'fail', 'detail_saved': mode != 'nodetail', 'reason': 'down'}))\n"
        "sys.exit(1 if mode == 'fail' else 0)\n")
    (tmp / "bin/alert").write_text(
        "import os, sys\nopen(os.environ['W'] + '/alert.log', 'a').write(sys.argv[-1] + '\\n')\n")
    for f in (tmp / "bin").iterdir():
        f.chmod(0o755)
    (tmp / "gh-world.json").write_text(json.dumps({"o/r": [
        {"number": 10, "headRefName": "sana/ask-1", "headRefOid": "a" * 40, "title": "fix (ASK-1)",
         "baseRefName": "main", "url": "u/10", "state": "OPEN"}],
        "branches": {"sana/ask-1": 2}, "branch_files": ["q-system/a.py"], "main_sha": "m1"}))

    def tk(st, labels, project="kipi-system"):
        return {"state_type": st, "labels": labels, "project": project, "title": "t", "description": "d"}
    (tmp / "linear.json").write_text(json.dumps({
        "ASK-1": tk("started", ["owner:sana"]), "ASK-2": tk("backlog", ["owner:sana"]),
        "ASK-3": tk("completed", ["owner:sana"]), "ASK-4": tk("backlog", ["owner:sana"], "elsewhere"),
        "ASK-50": tk("backlog", ["owner:sana"]), "ASK-51": tk("backlog", []),
    }))
    (tmp / "attempts.json").write_text("{}")
    (tmp / "lessons").mkdir()
    py = sys.executable
    return {
        "W": str(tmp), "PATH": os.environ.get("PATH", ""), "HOME": str(tmp),
        "CAP_LADDER_STATE": str(tmp / "state/state.json"),
        "CAP_LADDER_FINISH_RUNS": str(tmp / "state/finish-runs.jsonl"),
        "CAP_LADDER_RUNS": str(tmp / "state/runs.jsonl"),
        "CAP_LADDER_REPORT": str(tmp / "state/report.json"),
        "CAP_LADDER_BLOCKERS": str(tmp / "kipi/cap-ladder-blockers.json"),
        "CAP_LADDER_STATUS": str(tmp / "state/morning-status.jsonl"),
        "CAP_LADDER_LINEAR_LOG": str(tmp / "linear-writes.log"),
        "CAP_LADDER_ATTEMPTS": str(tmp / "attempts.json"),
        "CAP_LADDER_REVIEWS": str(tmp / "reviews"),
        "CAP_LADDER_WORKER_LOG": str(tmp / ".config/kipi/linear-worker.log"),
        "CAP_LADDER_ALERT_TO_LINEAR": f"{py} {tmp}/bin/fleet-alert",
        "CAP_LADDER_GH": f"{py} {tmp}/bin/gh",
        "CAP_LADDER_SYNC": f"{py} {tmp}/bin/sync",
        "KIPI_FOUNDER_NOTIFY_CMD": f"{py} {tmp}/bin/notify",
        "CAP_LADDER_ALERT": f"{py} {tmp}/bin/alert",
        "CAP_LADDER_FABLE": f"{py} {tmp}/bin/fable",
        "CAP_LADDER_DRAFTER": f"{py} {tmp}/bin/drafter",
        "CAP_LADDER_ARM": f"{py} {tmp}/bin/armer",
        "CAP_LADDER_PS": f"{tmp}/bin/ps",
        "CAP_LADDER_LINEAR_FIXTURE": str(tmp / "linear.json"),
        "KIPI_LANES_DIR": str(tmp / "lanes"),
        "CAP_LADDER_TARGETS": json.dumps([{"slug": "o/r", "project": "kipi-system"}]),
        "CAP_LADDER_MODEL_FP": "fp1",
        "CAP_LADDER_NOW": "2026-11-09T04:40:00+00:00",
        # Rung 0 (ASK-5802) grounds every first cap; an empty tmp corpus keeps
        # it off the live lessons dir and off the file's runtime bound.
        "KIPI_LESSONS_CORPORA": str(tmp / "lessons"),
    }


def mark_open_heads_read(env: dict) -> None:
    """Mark every open PR head read, unless CAP_TEST_UNREAD asks for a new head.

    Most worlds hold no review files, so without this every head is unread and the
    unread-head review answers before the rung under test.
    """
    if env.get("CAP_TEST_UNREAD") or not env.get("CAP_LADDER_REVIEWS"):
        return
    try:
        w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
    except (OSError, ValueError, KeyError):
        return
    Path(env["CAP_LADDER_REVIEWS"]).mkdir(parents=True, exist_ok=True)
    for slug, prs in w.items():
        for pr in prs if isinstance(prs, list) else []:
            if isinstance(pr, dict) and pr.get("state") == "OPEN" and pr.get("headRefOid"):
                mark_read(env, slug, w.get("live_heads", {}).get(str(pr.get("number"))) or pr["headRefOid"])


def ladder_result(env: dict, *args, script: Path = LADDER) -> subprocess.CompletedProcess:
    mark_open_heads_read(env)
    # The marker is the harness's switch, never a setting of the run under test.
    run_env = {k: v for k, v in env.items() if k != "CAP_TEST_UNREAD"}
    return subprocess.run([sys.executable, str(script), *args], env=run_env, capture_output=True, text=True, timeout=60)


def ladder(env: dict, *args, script: Path = LADDER) -> str:
    p = ladder_result(env, *args, script=script)
    return p.stdout + p.stderr


def ladder_rc(env: dict, *args, script: Path = LADDER) -> tuple[int, str]:
    p = ladder_result(env, *args, script=script)
    return p.returncode, p.stdout + p.stderr


def mark_read(env: dict, slug: str, *heads: str) -> None:
    """A tool reviewer's verdict at each head, under no PR number of the world (ASK-7786).

    The ladder reads an unread head before a step. The worlds here pin other rules, so their
    capped heads count as read; test_cap_ladder_unread_read.py owns the unread ones."""
    for h in heads:
        (Path(env["CAP_LADDER_REVIEWS"]) / f"{slug.replace('/', '_')}__pr-read-{h}.verdict.json").write_text(json.dumps(
            {"usable": True, "verdict": "REQUEST CHANGES", "reviewed_by": "claude-opus-5", "head_sha": h}))


def led(env: dict, *op) -> None:
    # A RECORDED CAP FOLLOWS AN ATTEMPT THAT COMMITTED (ASK-7787). The ladder no longer opens
    # a successor PR per rung: the open PR continues, and a cap at the head its rung was
    # taken on waits for rework. So a capout here moves the open PR's head, the commit the
    # attempt made. test_cap_ladder_no_same_head.py pins the unchanged-head case.
    # Only after a rung: a first cap has no rework before it, and other files' worlds
    # pin the PR's head (test_cap_ladder_closed_ticket_pr.py reads contents at it).
    st = Path(env.get("CAP_LADDER_STATE", "/nonexistent"))
    try:
        after_rung = bool(len(op) > 1 and (json.loads(st.read_text()).get(op[1]) or {}).get("history"))
    except (OSError, ValueError):
        after_rung = False
    if op and op[0] == "record-capout" and after_rung and not env.get("CAP_TEST_NO_REWORK"):
        p = Path(env["W"]) / "gh-world.json"
        w = json.loads(p.read_text())
        for prs in list(w.values()):
            for pr in prs if isinstance(prs, list) else []:
                if isinstance(pr, dict) and pr.get("state") == "OPEN" and pr.get("headRefOid"):
                    w["_rework"] = int(w.get("_rework", 0)) + 1
                    pr["headRefOid"] = format(w["_rework"], "x").rjust(40, "c")
        p.write_text(json.dumps(w))
    if op and op[0] == "record-capout" and not env.get("CAP_TEST_UNREAD"):
        for slug, prs in json.loads((Path(env["W"]) / "gh-world.json").read_text()).items():
            if "/" in slug and isinstance(prs, list):
                mark_read(env, slug, *[pr["headRefOid"] for pr in prs if pr.get("headRefOid")])
    subprocess.run([sys.executable, str(LEDGER), env["CAP_LADDER_ATTEMPTS"], *op],
                   env=env, capture_output=True, text=True, check=False)


def raised_prs(env: dict) -> list:
    """PR numbers in the ladder's own raise log, in order."""
    p = Path(env["CAP_LADDER_STATE"]).parent / "raises.jsonl"
    try:
        return [json.loads(l)["pr"] for l in p.read_text().splitlines() if l.strip()]
    except OSError:
        return []


def ledger_row(env: dict, issue: str) -> dict:
    return json.loads(Path(env["CAP_LADDER_ATTEMPTS"]).read_text()).get(issue) or {}


def finish_ran(env: dict, issue: str, pr, branch: str = "sana/ask-1", head: str = "") -> None:
    """The finish-runs.jsonl evidence the close rule needs, through the real verb."""
    subprocess.run([sys.executable, str(LADDER), "finish-record", "--issue", issue,
                    "--slug", "o/r", "--pr", str(pr), "--branch", branch,
                    "--run-id", f"test-finish-{issue}-{pr}", "--outcome", "ran",
                    "--head", head or "a" * 40], env=env, capture_output=True, text=True,
                   check=True)


def log(env: dict, name: str) -> list:
    p = Path(env["W"]) / f"{name}.log"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def writes(env: dict) -> list:
    p = Path(env["CAP_LADDER_LINEAR_LOG"])
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def reset(env: dict) -> None:
    for name in ("gh", "sync", "fable", "drafter"):
        (Path(env["W"]) / f"{name}.log").unlink(missing_ok=True)
    Path(env["CAP_LADDER_LINEAR_LOG"]).unlink(missing_ok=True)


def world(env: dict, **kw) -> None:
    p = Path(env["W"]) / "gh-world.json"
    w = json.loads(p.read_text())
    for k, v in kw.items():
        if k == "fable":
            w.setdefault("fable", {}).update(v)
        else:
            w[k] = v
    p.write_text(json.dumps(w))


def edit_ticket(env: dict, issue: str, **kw) -> None:
    p = Path(env["CAP_LADDER_LINEAR_FIXTURE"])
    d = json.loads(p.read_text())
    d[issue].update(kw)
    p.write_text(json.dumps(d))


def at(env: dict, day: int) -> None:
    from datetime import datetime, timedelta, timezone
    env["CAP_LADDER_NOW"] = (datetime(2026, 11, 9, 4, 40, tzinfo=timezone.utc) + timedelta(days=day)).isoformat()


def three_rungs(env: dict) -> None:
    """Rungs 1 to 3, one cap each, so the next cap is rung 4."""
    for day in (0, 1, 2):
        at(env, day)
        led(env, "record-capout", "ASK-1", f"cap {day}")
        ladder(env, "--apply")


def case_rungs(script: Path = LADDER) -> bool:
    """Rungs 1 to 3 on one ticket. Returns whether rung 1's clear held."""
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
        ladder(env, "--apply", script=script)
        a_clear = not ledger_row(env, "ASK-1").get("capout")
        if script != LADDER:
            return a_clear
        gh = log(env, "gh")
        check("rung 1: the capped PR stays open, nothing deleted (ASK-7787)",
              not any(c[:2] == ["pr", "close"] for c in gh) and not any("--delete-branch" in c for c in gh), gh)
        check("rung 1: no new PR opens at the same head (ASK-7787)",
              not any(c[:2] == ["pr", "create"] for c in gh), gh)
        check("rung 1: the one ladder round goes to the kept PR #10", raised_prs(env) == [10], raised_prs(env))
        check("rung 1: the capout record is cleared, so the redrives re-enter it", a_clear, ledger_row(env, "ASK-1"))
        check("rung 1: Fable writes an RCA (--kind rca) before the work continues",
              any(c[:2] == ["--kind", "rca"] for c in log(env, "fable")), log(env, "fable"))
        check("rung 1: the ticket is requeued and the comment names the next rung",
              any(c[:2] == ["requeue", "ASK-1"] for c in log(env, "sync"))
              and any(c[0] == "progress" and "rung 2" in c[2] for c in log(env, "sync")), log(env, "sync"))
        reset(env)
        ladder(env, "--apply")
        check("idempotent: a second run with no new cap writes nothing",
              not log(env, "sync") and not writes(env), log(env, "sync"))
        at(env, 1)
        led(env, "record-capout", "ASK-1", "again")
        ladder(env, "--apply")
        check("rung 2: the next attempt runs on Codex (ledger flag the worker reads)",
              ledger_row(env, "ASK-1").get("ladder_runner_codex") is True)
        at(env, 2)
        reset(env)
        led(env, "record-capout", "ASK-1", "again")
        ladder(env, "--apply")
        check("rung 3: needs-scope goes on and the drafter rewrites this one issue",
              ["label", "ASK-1", "needs-scope"] in log(env, "sync")
              and any("--issue" in c and "ASK-1" in c for c in log(env, "drafter")), log(env, "sync"))
        check("rung 3: the comment names rung 4 (finish), never a timed retry",
              any(c[0] == "progress" and "rung 4 (finish)" in c[2] for c in log(env, "sync")))
        return a_clear


def decision_world(answers: list):
    """Rungs 1 to 3, then rung 4 (finish). The next cap is rung 5 (decide)."""
    td = tempfile.TemporaryDirectory()
    env = make_world(Path(td.name))
    three_rungs(env)
    at(env, 3)
    led(env, "record-capout", "ASK-1", "fourth cap")
    ladder(env, "--apply")
    finish_ran(env, "ASK-1", 10)
    reset(env)
    world(env, fable={"ASK-1": answers})
    at(env, 4)
    led(env, "record-capout", "ASK-1", "fifth cap")
    return td, env


def finish_then_decide(env: dict, day: int, issue: str, why: str) -> str:
    """A hold no longer closes the PR, so re-entry keeps the rung and decides on it.

    decision_world already recorded a real finish run for the PR the release
    reuses, so the next cap after the release goes straight to decide.
    """
    at(env, day)
    led(env, "record-capout", issue, why)
    return ladder(env, "--apply")


def _pr_state(env: dict, number: int = 10) -> str:
    w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
    return next((p.get("state") for p in w.get("o/r", []) if p.get("number") == number), "")


def _report(env: dict) -> list:
    p = Path(env["CAP_LADDER_REPORT"])
    return (json.loads(p.read_text()).get("rows") or []) if p.exists() else []


def case_decisions() -> None:
    # A SPLIT answer is refused: the ladder files no ticket, leaves the PR open,
    # and the decide rung ends with a red row after two unusable answers.
    td, env = decision_world([SPLIT_ANSWER, SPLIT_ANSWER])
    out = ladder(env, "--apply")
    w = writes(env)
    red = [r for r in _report(env) if r.get("issue") == "ASK-1" and r.get("red")]
    check("SPLIT is refused: 0 tickets, the PR stays open, the decide row is red",
          not any(x["op"] == "create" for x in w)
          and not any(x["op"] == "state" and x.get("type") == "completed" for x in w)
          and _pr_state(env) == "OPEN" and red
          and "SPLIT is not an option any more" in out, (w, out, red))
    fable = log(env, "fable")
    second_reason = fable[-1][fable[-1].index("--reason") + 1]
    check("both decision asks use --decide any, and the second reason keeps why and adds the refusal",
          sum(1 for c in fable if c[:2] == ["--kind", "rca"]) == 2
          and all(c[c.index("--decide") + 1] == "any" for c in fable)
          and second_reason.startswith("capout cap (capout); ")
          and "SPLIT is not an option any more" in second_reason,
          fable)
    td.cleanup()

    td, env = decision_world([CLOSE_ANSWER])
    ladder(env, "--apply")
    w = writes(env)
    st = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
    check("CLOSE with evidence: Canceled, the evidence is on the cancel comment and the PR comment",
          {"op": "state", "issue": "ASK-1", "type": "canceled"} in w
          and any(c[0] == "progress" and "rca-ASK-1" in c[2] and "every required check passed" in c[2]
                  for c in log(env, "sync"))
          and any(c[:2] == ["pr", "close"] and "every required check passed" in " ".join(c)
                  for c in log(env, "gh")), (w, log(env, "sync"), log(env, "gh")))
    check("a decide that was applied adds history rung 5 and the PR's own branch",
          (st.get("ASK-1", {}).get("history") or [{}])[-1].get("rung") == 5
          and (st["ASK-1"]["history"][-1].get("branch") == "sana/ask-1"), st)
    check("the canceled head was saved before the cancel",
          bool(st["ASK-1"].get("canceled_head"))
          and st["ASK-1"].get("canceled_head") == (st["ASK-1"].get("decision") or {}).get("decided_head"),
          st)
    td.cleanup()

    no_evidence = RCA + "DECISION: CLOSE\n"
    td, env = decision_world([no_evidence, no_evidence])
    out = ladder(env, "--apply")
    check("CLOSE without an EVIDENCE line is refused: nothing canceled, the PR stays open, red",
          not any(x["op"] == "state" and x.get("type") == "canceled" for x in writes(env))
          and _pr_state(env) == "OPEN" and "EVIDENCE" in out
          and any(r.get("issue") == "ASK-1" and r.get("red") for r in _report(env)),
          (writes(env), out))
    td.cleanup()

    # PR #903 round 1, Codex P2: a CLOSE whose cancel failed is retried AS
    # DECIDED. The second answer is another valid CLOSE, so a fresh decide() shows.
    td, env = decision_world([CLOSE_ANSWER, CLOSE_ANSWER])
    env["CAP_LADDER_LINEAR_FAIL"] = "state"
    ladder(env, "--apply")
    env.pop("CAP_LADDER_LINEAR_FAIL")
    ladder(env, "--apply")
    w = writes(env)
    check("CLOSE retry: a failed cancel is retried as CLOSE, no second RCA, no SPLIT",
          {"op": "state", "issue": "ASK-1", "type": "canceled"} in w
          and not any(x["op"] == "create" for x in w)
          and sum(1 for c in log(env, "fable") if c[:2] == ["--kind", "rca"]) == 1, (w, log(env, "fable")))
    td.cleanup()

    td, env = decision_world([RCA + "DECISION: BLOCKED-ON ASK-50\n"])
    ladder(env, "--apply")
    bpath = Path(env["CAP_LADDER_BLOCKERS"])
    blockers = json.loads(bpath.read_text()) if bpath.exists() else {}
    check("BLOCKED-ON an owned ticket: a blocks relation, the hold flag, the blocker counted",
          {"op": "relate", "blocker": "ASK-50", "blocked": "ASK-1"} in writes(env)
          and ledger_row(env, "ASK-1").get("ladder_hold") is True and blockers == {"ASK-50": 1},
          (writes(env), blockers))
    quiet, out = True, ""
    for day in (10, 17, 31):
        reset(env)
        at(env, day)
        out = ladder(env, "--apply")
        quiet = quiet and not log(env, "sync") and "waiting for it to close" in out
    check("an unchanged held ticket does NOT re-enter after 7, 14 or 28 days, and says what it waits on",
          quiet and ledger_row(env, "ASK-1").get("ladder_hold") is True, out)
    edit_ticket(env, "ASK-50", labels=[])
    ladder(env, "--apply")
    rep = json.loads(Path(env["CAP_LADDER_REPORT"]).read_text())["rows"]
    check("a blocker that lost its owner is RED in the report (a dead end the sweep flags)",
          any(r["issue"] == "ASK-1" and r.get("red") for r in rep), rep)
    # PR #662 round 4, minor: unreadable is not ownerless. linear-owner-sweep.py,
    # the consumer the docstring names for a red row, cannot fix a failed read.
    fx = Path(env["CAP_LADDER_LINEAR_FIXTURE"])
    tickets = json.loads(fx.read_text())
    tickets.pop("ASK-50")
    fx.write_text(json.dumps(tickets))
    out = ladder(env, "--apply")
    rep = json.loads(Path(env["CAP_LADDER_REPORT"]).read_text())["rows"]
    check("an unreadable blocker is NOT red as ownerless; the hold stays and the next run reads it again",
          not any(r["issue"] == "ASK-1" and r.get("red") for r in rep) and "no owner" not in out
          and ledger_row(env, "ASK-1").get("ladder_hold") is True, (out, rep))
    td.cleanup()

    td, env = decision_world([RCA + "DECISION: BLOCKED-ON waiting for the vendor to answer\n",
                              RCA + "DECISION: SPLIT\nSUBTICKET: a :: b\n"])
    out = ladder(env, "--apply")
    check("a free-text BLOCKED-ON and then SPLIT are both refused: no ticket, PR open, red",
          "free text" in out and "SPLIT is not an option any more" in out
          and not any(x["op"] == "create" for x in writes(env)) and _pr_state(env) == "OPEN"
          and any(r.get("issue") == "ASK-1" and r.get("red") for r in _report(env)),
          (out, writes(env)))
    td.cleanup()

    td, env = decision_world([RCA + "DECISION: BLOCKED-ON ASK-51\n", RCA + "no decision here\n"])
    out = ladder(env, "--apply")
    w = writes(env)
    check("a blocker with no owner is refused; two unusable answers leave no ticket and a red row",
          "no owner" in out and not any(x["op"] == "create" for x in w)
          and any(r.get("issue") == "ASK-1" and r.get("red") for r in _report(env)), (out, w))
    td.cleanup()

    td, env = decision_world([RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: spend: approve the vendor plan\n"])
    ladder(env, "--apply")
    st = Path(env["CAP_LADDER_STATUS"])
    rows = [json.loads(l) for l in st.read_text().splitlines()] if st.exists() else []
    check("FOUNDER-DECISION lands in the morning status file and pages nobody",
          any(r["issue"] == "ASK-1" and "vendor" in r["ask"] for r in rows)
          and ledger_row(env, "ASK-1").get("ladder_hold") is True, rows)
    td.cleanup()

    td, env = decision_world([""])
    ladder(env, "--apply")
    rep = _report(env)
    check("a capped ticket with no decision record is RED in the report, never silent",
          any(r["issue"] == "ASK-1" and r.get("red") and r.get("decision") is None for r in rep)
          and ledger_row(env, "ASK-1").get("capout") is True, rep)
    td.cleanup()

    # ASK-6025: markdown is handled in ONE place, normalize_answer(), applied in
    # decide() before every parser.
    spec = importlib.util.spec_from_file_location("cap_ladder_norm", LADDER)
    cl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cl)

    def dec(t):
        m = cl.last_decision(cl.normalize_answer("SURFACE: s\n" + t + "\n"))
        return m and (m.group(1), m.group(2).strip())
    forms = {"**DECISION:** SPLIT": ("SPLIT", ""), "- DECISION: SPLIT": ("SPLIT", ""),
             "*DECISION:* SPLIT": ("SPLIT", ""), "1. DECISION: CLOSE": ("CLOSE", ""),
             "**DECISION**: CLOSE": ("CLOSE", ""), "__DECISION__: CLOSE": ("CLOSE", ""),
             "DECISION: **CLOSE**": ("CLOSE", ""), "## DECISION: CLOSE": ("CLOSE", ""),
             "> DECISION: CLOSE": ("CLOSE", ""),
             "DECISION: BLOCKED-ON **ASK-50**": ("BLOCKED-ON", "ASK-50"),
             "**DECISION:** BLOCKED-ON `https://github.com/o/r/pull/9`": ("BLOCKED-ON", "https://github.com/o/r/pull/9"),
             "**DECISION: BLOCKED-ON ASK-50**": ("BLOCKED-ON", "ASK-50")}
    got = {f: dec(f) for f in forms}
    check("normalized: bold, italic, underscore, list, heading and quote DECISION forms give SPLIT, CLOSE and "
          "BLOCKED-ON with a clean target", got == forms, {f: g for f, g in got.items() if g != forms[f]})
    junk = ["no decision here", "The DECISION: SPLIT is what I would pick"]
    check("normalized: prose and a mid-sentence DECISION still do not parse",
          not any(dec(j) for j in junk), [j for j in junk if dec(j)])
    check("the LAST DECISION line wins: a STOP bullet naming CLOSE does not outrank the answer's SPLIT",
          dec("STOP: x\n- **DECISION: CLOSE** was tried\nNEXT: y\nDECISION: SPLIT") == ("SPLIT", ""),
          dec("STOP: x\n- **DECISION: CLOSE** was tried\nNEXT: y\nDECISION: SPLIT"))
    # Values that start or end in code but are not wrapped must keep every character.
    plain = (RCA + "NEXT: `kipi review 9` then read the log\nDECISION: SPLIT\n"
             "SUBTICKET: part one :: one works\nREFUTE: run `y`")
    check("a plain answer is byte-identical after normalizing", cl.normalize_answer(plain) == plain,
          cl.normalize_answer(plain))

    td, env = decision_world([RCA + "**DECISION:** BLOCKED-ON **ASK-50**\n"])
    ladder(env, "--apply")
    check("a bold BLOCKED-ON with a bold target reaches check_blocker clean: related and held, no SPLIT",
          {"op": "relate", "blocker": "ASK-50", "blocked": "ASK-1"} in writes(env)
          and not any(x["op"] == "create" for x in writes(env)), writes(env))
    td.cleanup()

    # The recorded 5-2 ASK-5322 answer, bolded the way 5-2 bolds its triage labels.
    rec = (Path(__file__).resolve().parent / "fixtures/fable-rung4/ask-5322-fable-5-2.md").read_text()
    bold = re.sub(r"^(SURFACE|STRUCTURAL|STOP|NEXT|REFUTE|DECISION):", r"**\1:**", rec, flags=re.M)
    bold = re.sub(r"^SUBTICKET: (.+?) :: ", r"- **SUBTICKET:** **\1** :: ", bold, flags=re.M)
    check("the recorded and bolded answers still parse as SPLIT, so the refusal is of a real decision",
          cl.last_decision(cl.normalize_answer(rec)).group(1) == "SPLIT"
          and cl.last_decision(cl.normalize_answer(bold)).group(1) == "SPLIT")
    for label, answer in (("bolded", bold), ("recorded", rec)):
        td, env = decision_world([answer, answer])
        out = ladder(env, "--apply")
        w = writes(env)
        check(f"{label} claude-fable-5-2 SPLIT answer is refused: 0 tickets, PR open, red row",
              not any(x["op"] == "create" for x in w)
              and not any(x["op"] == "state" and x.get("type") == "completed" for x in w)
              and _pr_state(env) == "OPEN"
              and any(r.get("issue") == "ASK-1" and r.get("red") for r in _report(env))
              and "SPLIT is not an option any more" in out, (w, out))
        td.cleanup()


def _merged_read_world(td: str, fault: bool) -> dict:
    env = make_world(Path(td))
    env["CAP_TEST_NO_REWORK"] = "1"
    issue, pr, branch = "ASK-1", 10, "sana/ask-1"
    old_head, head = "a" * 40, "c" * 40
    names = {1: "rca", 2: "runner", 3: "rescope", 4: "finish"}
    history = [{"rung": r, "name": names[r],
                "at": f"2026-11-0{3 + r}T00:00:00+00:00", "sigs": [], "rca": "x",
                "new_pr": "", "head": old_head, "pr": pr, "branch": branch}
               for r in range(1, 5)]
    world(env, **{"o/r": [{"number": pr, "headRefName": branch, "headRefOid": head,
                           "title": "fix (ASK-1)", "baseRefName": "main", "url": "u/10",
                           "state": "OPEN"}],
                   "branches": {branch: 2}, "branch_heads": {branch: head},
                   "merged": {"o/r": [{"number": 9, "title": "x (ASK-1)",
                                       "headRefName": "sana/ask-1-b",
                                       "mergedAt": "2026-11-08T12:00:00Z"}]},
                   "fable": {issue: [CLOSE_ANSWER]}})
    Path(env["CAP_LADDER_STATE"]).parent.mkdir(parents=True, exist_ok=True)
    Path(env["CAP_LADDER_STATE"]).write_text(json.dumps({issue: {
        "rung": 4, "history": history, "handled_head": old_head,
        "last_at": "2026-11-07T00:00:00+00:00"}}))
    led(env, "record-capout", issue, "capped")
    if fault:
        gh = Path(env["W"]) / "bin/gh"
        text = gh.read_text()
        old = 'if a[:2] == ["pr", "list"] and "merged" in a:\n'
        new = old + '    sys.stderr.write("HTTP 403: API rate limit exceeded\\n"); sys.exit(1)\n'
        assert old in text
        gh.write_text(text.replace(old, new, 1))
    return env


def case_merged_read_fault() -> None:
    """A failed merged-PR read waits; it is not an empty merge history."""
    with tempfile.TemporaryDirectory() as td:
        env = _merged_read_world(td, fault=True)
        rc, out = ladder_rc(env, "--apply")
        row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}
        rows = _report(env)
        wait = "the merged PRs for ASK-1 could not be read"
        check("merged read fault: the PR stays open, no rung and no model call",
              rc == 0 and _pr_state(env) == "OPEN" and len(row.get("history") or []) == 4
              and not log(env, "fable")
              and not any(c[:2] == ["pr", "close"] for c in log(env, "gh")), (rc, out, row))
        check("merged read fault: the report row names the unread merged list",
              wait in out and any(r.get("waiting_on") == wait for r in rows), (out, rows))
        with tempfile.TemporaryDirectory() as dry_td:
            env = _merged_read_world(dry_td, fault=True)
            dry = ladder(env)
            check("merged read fault: a dry run prints the same wait",
                  wait in dry, dry)
    with tempfile.TemporaryDirectory() as td:
        env = _merged_read_world(td, fault=False)
        rc, out = ladder_rc(env, "--apply")
        row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}
        wait = "the merged PRs for ASK-1 could not be read"
        check("merged read ok: the merge still resets the branch count to rung 1",
              rc == 0 and (row.get("history") or [{}])[-1].get("rung") == 1
              and _pr_state(env) == "OPEN" and wait not in out, (rc, out, row))

    spec = importlib.util.spec_from_file_location("cap_ladder_last_merge", LADDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    original = mod.run
    try:
        for label, rc, out in (("gh failure", 1, ""), ("empty body", 0, ""),
                               ("bad json", 0, "not json"),
                               ("not a list", 0, '{"number": 1}'),
                               ("non-object rows", 0, "[1]")):
            mod.run = lambda argv, rc=rc, out=out: (rc, out)
            check(f"last_merge: {label} is unreadable, not an empty merge history",
                  mod.last_merge("o/r", "ASK-1") is None, (rc, out))
        mod.run = lambda argv: (0, "[]")
        check("last_merge: an empty list still means nothing merged",
              mod.last_merge("o/r", "ASK-1") == "", "[]")
    finally:
        mod.run = original


def case_events() -> None:
    for name, poke in (
            ("(a) the blocker ticket closed", lambda e: edit_ticket(e, "ASK-50", state_type="completed")),
            ("(b) a file the last attempt touched changed on main", lambda e: world(e, changed=["q-system/a.py"])),
            ("(b) a file the RCA names changed on main", lambda e: world(e, changed=["q-system/x.py"])),
            ("(c) the description was edited", lambda e: edit_ticket(e, "ASK-1", description="rewritten")),
            ("(d) the model config changed", lambda e: e.update(CAP_LADDER_MODEL_FP="fp2"))):
        td, env = decision_world([RCA + "DECISION: BLOCKED-ON ASK-50\n"])
        ladder(env, "--apply")
        reset(env)
        at(env, 4)
        poke(env)
        out = ladder(env, "--apply")
        check(f"event {name} re-enters the held ticket",
              ledger_row(env, "ASK-1").get("ladder_hold") is not True
              and any(c[:2] == ["requeue", "ASK-1"] for c in log(env, "sync")) and "re-entered" in out, out)
        td.cleanup()
    td, env = decision_world([RCA + "DECISION: BLOCKED-ON ASK-50\n"])
    ladder(env, "--apply")
    reset(env)
    at(env, 4)
    world(env, changed=["some/unrelated.py"])
    ladder(env, "--apply")
    check("a change on main to an unrelated file is not an event", not log(env, "sync"))
    td.cleanup()


def case_edges() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        for _ in range(3):
            led(env, "bump-attempt", "ASK-2", "no PR opened")
            led(env, "bump-attempt", "ASK-4", "no PR opened")
        led(env, "record-capout", "ASK-3", "closed ticket")
        out = ladder(env)
        check("dry: without --apply nothing is written",
              not log(env, "sync") and not log(env, "fable") and "[dry]" in out, out)
        ladder(env, "--apply")
        check("attempts spent, no PR, no branch: count cleared and requeued, no PR opened",
              "count" not in ledger_row(env, "ASK-2") and any(c[:2] == ["requeue", "ASK-2"] for c in log(env, "sync"))
              and not any(c[:2] == ["pr", "create"] and "sana/ask-2" in c for c in log(env, "gh")))
        check("a closed ticket is left alone", not any("ASK-3" in c for c in log(env, "sync")))
        out = ladder(env, "--apply")
        check("a ticket with no dispatch target names the router tickets and writes nothing",
              not any("ASK-4" in c for c in log(env, "sync")) and "ASK-3959" in out, out)
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        world(env, branches={"sana/ask-1": 2, "sana/ask-2": 2})
        for _ in range(3):
            led(env, "bump-attempt", "ASK-2", "no PR opened")
        ladder(env, "--apply")
        check("no open PR but the branch holds commits: a PR opens from it, so the worker resumes there",
              any(c[:2] == ["pr", "create"] and "sana/ask-2" in c for c in log(env, "gh")))
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        world(env, create_fails=True, **{"o/r": []})          # the PR was closed first (WIP release)
        led(env, "record-capout", "ASK-1", "x")
        out = ladder(env, "--apply")
        check("a PR that cannot open from the branch keeps the cap record, so the next run retries",
              ledger_row(env, "ASK-1").get("capout") is True and "retries" in out, out)
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        (Path(td) / "reviews" / ".round-cap-o_r-pr-10").write_text("")
        ladder(env, "--apply")
        check("a review-capped open PR continues: no close, no new PR (ASK-7787)",
              not any(c[:2] in (["pr", "create"], ["pr", "close"]) for c in log(env, "gh")), log(env, "gh"))
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        led(env, "record-capout", "ASK-1", "x")
        (Path(td) / "ps.txt").write_text("bash converge.sh --issue ASK-1 --max-rounds 4\n")
        ladder(env, "--apply")
        check("a live converge on the issue holds the ladder off", not log(env, "sync"))


def case_worker() -> None:
    src = (SCRIPTS / "linear-worker.sh").read_text()
    code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    hold, dry = code.find('get "$ISSUE" ladder_hold'), code.find('[dry] would work $ISSUE')
    check("worker: skips a ticket holding ladder_hold before the dry pick", hold != -1 and hold < dry)
    m = re.search(r"^ladder_runner_for\(\) \{.*?^\}", src, re.S | re.M)
    check("worker: ladder_runner_for exists and the primary launch branches on it",
          bool(m) and "primary_run()" in code and 'ladder_runner_for "$ISSUE")" = "codex"' in code
          # ASK-5847: the call keeps its rc for the timeout WIP step, then branches.
          and "primary_run; PRIMARY_RC=$?" in code and 'if [ "$PRIMARY_RC" = "0" ]; then' in code)
    if m:
        with tempfile.TemporaryDirectory() as td:
            led_path = Path(td) / "a.json"
            led_path.write_text(json.dumps({"ASK-9": {"ladder_runner_codex": True}}))
            sh = f'LEDGER="{LEDGER}"; ATTEMPTS="{led_path}"\n{m.group(0)}\n' \
                 'printf "[%s][%s]" "$(ladder_runner_for ASK-9)" "$(ladder_runner_for ASK-8)"'
            got = subprocess.run(["bash", "-c", sh], capture_output=True, text=True).stdout
            check("worker: the flag set means codex, unset means the default runner", got == "[codex][]", got)
    s, e = src.find("PRIORITY_RANK = {"), src.find("pool.sort(key=pick_order_key)")
    check("worker: the pick order reads cap-ladder-blockers.json", s != -1 and e != -1)
    if s != -1 and e != -1:
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "cap-ladder-blockers.json").write_text(json.dumps({"ASK-B": 2}))
            pool = [{"identifier": "ASK-A", "priority": 2, "createdAt": "2026-01-01"},
                    {"identifier": "ASK-B", "priority": 2, "createdAt": "2026-06-01"},
                    {"identifier": "ASK-U", "priority": 1, "createdAt": "2026-09-01"}]
            ns = {"pool": pool, "state_dir": td, "json": json, "os": os, "expired_park": lambda i: False,
                  # The critical tier (ASK-7452) is defined above this span; none is critical here.
                  "is_critical": lambda i: False}
            exec(src[s:e + len("pool.sort(key=pick_order_key)")], ns)
            got = [i["identifier"] for i in ns["pool"]]
            check("worker: a ticket blocking 2 others is picked before an equal-priority ticket blocking 0, "
                  "and never ahead of a higher band", got == ["ASK-U", "ASK-B", "ASK-A"], got)


def case_sites() -> None:
    def code(path: Path) -> str:
        return "\n".join(l for l in path.read_text().splitlines() if not l.lstrip().startswith("#"))
    worker = code(SCRIPTS / "linear-worker.sh")
    check("site: linear-worker.sh no longer asks for 'Human action needed'", "Human action needed" not in worker)
    check("site: linear-worker.sh no longer pages 'needs a human' at its attempts cap",
          "stuck after $MAX_ATTEMPTS attempts - needs a human" not in worker)
    check("site: converge.sh no longer parks 'until you clear it'", "until you clear it" not in code(SCRIPTS / "converge.sh"))
    check("site: pr-review-agent.sh no longer asks for 'a human decision' or files the cap ticket",
          "needs a human decision" not in code(SCRIPTS / "pr-review-agent.sh")
          and "decide merge, rework or close" not in code(SCRIPTS / "pr-review-agent.sh"))
    check("site: ci-redrive.py no longer waits 'until a human clears'",
          "until a human clears" not in (SCRIPTS / "ci-redrive.py").read_text())
    for f in ("linear-worker.sh", "converge.sh", "pr-review-agent.sh", "ci-redrive.py", "review-redrive.py"):
        check(f"site: {f} names cap-ladder.py as the next step", "cap-ladder.py" in (SCRIPTS / f).read_text())
    check("ladder: no timed re-entry is left in the code",
          LADDER.exists() and not re.search(r"COOLDOWN|cooldown_days", LADDER.read_text()))


def case_review_fixes() -> None:
    """PR #662 review round 1, each major pinned."""
    # major 2: a gh fault on the compare is not "no branch".
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        world(env, compare_fails=True)
        for _ in range(3):
            led(env, "bump-attempt", "ASK-2", "no PR opened")
        out = ladder(env, "--apply")
        check("review: a gh fault on the branch compare keeps the cap and retries, never clears it",
              ledger_row(env, "ASK-2").get("count") == 3 and "retries" in out
              and not any(c[:2] == ["requeue", "ASK-2"] for c in log(env, "sync")), out)
    # A SPLIT files nothing and carries no labels: the ladder has no create.
    td, env = decision_world([SPLIT_ANSWER, SPLIT_ANSWER])
    out = ladder(env, "--apply")
    check("review: a SPLIT answer files no ticket and leaves the PR open",
          not any(x["op"] == "create" for x in writes(env)) and _pr_state(env) == "OPEN"
          and "SPLIT is not an option any more" in out, (writes(env), out))
    td.cleanup()
    # major 3: the founder ask has a reader, a resolve command, and resolving releases the hold.
    td, env = decision_world([RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: access: grant the repo token\n"])
    ladder(env, "--apply")
    import importlib.util
    spec = importlib.util.spec_from_file_location("fa", str(SCRIPTS / "founder_asks.py"))
    fa = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fa)
    rows, err = fa.collect(None, {}, status=Path(env["CAP_LADDER_STATUS"]))
    check("review: founder_asks.py renders the ask with the command that resolves it",
          err is None and any("ASK-1" in r and "--resolve ASK-1" in r for r in rows), (rows, err))
    out = ladder(env, "--resolve", "ASK-1", "--note", "token granted")
    rows2 = (fa.collect(None, {}, status=Path(env["CAP_LADDER_STATUS"])) or ([], None))[0]   # None is OFF: nothing open
    reset(env)
    at(env, 4)
    out2 = ladder(env, "--apply")
    check("review: --resolve marks it resolved, the brief drops it, and the held ticket re-enters",
          "1 ask for" in out and not rows2 and "founder decision is resolved" in out2
          and ledger_row(env, "ASK-1").get("ladder_hold") is not True, (out, rows2, out2))
    td.cleanup()
    src = (SCRIPTS / "morning-brief.py").read_text()
    check("review: the morning brief registers founder_asks.py", '"founder_asks.py"' in src)


def case_review_round2() -> None:
    """PR #662 review round 2, each finding pinned."""
    td, env = decision_world([RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: access: grant token A\n",
                              RCA,
                              RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: spend: approve plan B\n"])
    ladder(env, "--apply")                                  # hold 1, ask A
    ladder(env, "--resolve", "ASK-1")                       # A resolved
    at(env, 4)
    ladder(env, "--apply")                                  # re-enters on A, on a new PR
    finish_then_decide(env, 5, "ASK-1", "fifth cap")        # finish that PR, then hold 2, ask B
    reset(env)
    at(env, 7)
    out = ladder(env, "--apply")
    check("round 2 major: a resolved earlier ask does NOT release a later founder hold on the same issue",
          ledger_row(env, "ASK-1").get("ladder_hold") is True and not log(env, "sync"), out)
    rows = [json.loads(l) for l in Path(env["CAP_LADDER_STATUS"]).read_text().splitlines()]
    check("round 2 minor: two distinct asks on one issue are both listed, each with its own id",
          len({r["id"] for r in rows}) == 2 and sum(1 for r in rows if not r["resolved"]) == 1, rows)
    ladder(env, "--founder-ask", "ASK-1", "founder-decision", "access: a third thing")
    ladder(env, "--resolve", "ASK-1", "--note", "only the newest")
    rows = [json.loads(l) for l in Path(env["CAP_LADDER_STATUS"]).read_text().splitlines()]
    check("round 2 minor: --resolve ISSUE resolves only its newest open ask",
          sum(1 for r in rows if not r["resolved"]) == 1 and [r["note"] for r in rows if r.get("note")] == ["only the newest"] or
          sum(1 for r in rows if r.get("note") == "only the newest") == 1, rows)
    td.cleanup()


def case_pytest_refusal() -> None:
    """PR #662 round 2, minor: the live-path refusal runs before every verb.

    HOME and every seam point at a temp world, so even a broken refusal reaches
    no live path; only CAP_LADDER_STATE is unset, which is what the refusal keys
    on. (This check once ran with the real HOME: a regression in the refusal
    would have written the real morning status file.)
    """
    for verb in (["--apply"], ["--resolve", "ASK-1"], ["--founder-ask", "ASK-1", "founder-decision", "spend: x"]):
        with tempfile.TemporaryDirectory() as td:
            env = make_world(Path(td))
            env.pop("CAP_LADDER_STATE")
            env["PYTEST_CURRENT_TEST"] = "x"
            p = subprocess.run([sys.executable, str(LADDER), *verb], env=env, capture_output=True, text=True)
            check(f"under pytest without CAP_LADDER_STATE, {verb[0]} is refused (exit 4) before it reads or writes",
                  p.returncode == 4 and not log(env, "gh") and not Path(env["CAP_LADDER_STATUS"]).exists()
                  and not (Path(td) / ".local").exists(), p.stdout + p.stderr)


def case_ask_lifecycle() -> None:
    """ONE founder ask, its whole life, through the real CLI (ASK-4069).

    PR #662 spent three review rounds on this channel and each fix caused the
    next round's major, because each round pinned only the scenario the reviewer
    named. Round 3's bug was the "re-cap with the same ask" step below: the
    dedupe returned "", the hold stored it, and no resolve could release it.
    So this case walks every step in order, against the real writer
    (--apply, --founder-ask, --resolve) and the real reader (founder_asks.collect).
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location("fa_life", str(SCRIPTS / "founder_asks.py"))
    fa = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fa)
    A = "access: grant the repo token"
    td, env = decision_world([RCA + f"DECISION: BLOCKED-ON FOUNDER-DECISION: {A}\n",
                              RCA + f"DECISION: BLOCKED-ON FOUNDER-DECISION: {A}\n",
                              RCA + f"DECISION: BLOCKED-ON FOUNDER-DECISION: {A}\n",
                              RCA,
                              RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: spend: approve plan B\n"])
    status = Path(env["CAP_LADDER_STATUS"])

    def rows():
        return [json.loads(l) for l in status.read_text().splitlines()] if status.exists() else []

    def held_on():
        st = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}
        return st.get("held"), (st.get("decision") or {}).get("ask_id")

    def hold_flag():
        return ledger_row(env, "ASK-1").get("ladder_hold") is True

    try:
        ladder(env, "--apply")                                    # 1. create + hold
        held, x = held_on()
        check("lifecycle 1: a FOUNDER-DECISION holds the ticket on the id of its one open ask",
              held is True and hold_flag() and bool(x) and [r["id"] for r in rows()] == [x], (held, x, rows()))
        out = ladder(env, "--founder-ask", "ASK-1", "founder-decision", A)   # 2. dedupe
        check("lifecycle 2: the same ask again is not a second row, and the CLI names the open id",
              len(rows()) == 1 and x in out, (out, rows()))
        fa_rows, err = fa.collect(None, {}, status=status)
        check("lifecycle 2: the brief lists it once, with the command that resolves that id",
              err is None and len(fa_rows) == 1 and f"--resolve {x}" in fa_rows[0], (fa_rows, err))
        at(env, 4)                                                # 3. release on event (b)
        world(env, changed=["q-system/a.py"])
        out = ladder(env, "--apply")
        world(env, changed=[])
        check("lifecycle 3: event (b) releases the hold while the ask is still open",
              "re-entered" in out and not hold_flag() and held_on()[0] is False, out)
        # 4. re-cap. The release opened a new PR, so rung 4 finishes that PR first;
        # the next cap asks the same decision again on it.
        finish_then_decide(env, 5, "ASK-1", "fifth cap")
        held, x2 = held_on()
        check("lifecycle 4: re-capped on the same ask, the hold waits on the SAME open id (round 3 major)",
              held is True and hold_flag() and x2 == x and len(rows()) == 1, (held, x, x2, rows()))
        at(env, 7)                                                # 5. resolve by id
        out = ladder(env, "--resolve", x, "--note", "token granted")
        check("lifecycle 5: --resolve <id> resolves exactly that ask and says so",
              "1 ask" in out and [r["resolved"] for r in rows()] == [True], (out, rows()))
        reset(env)
        at(env, 8)
        out = ladder(env, "--apply")
        check("lifecycle 5: the next run releases the hold that waited on it",
              "founder decision is resolved" in out and not hold_flag() and held_on()[0] is False, out)
        # 6. a second, distinct ask. Again the release opened a new PR, so finish
        # runs on it before the decision that names a different ask.
        finish_then_decide(env, 8, "ASK-1", "sixth cap")
        held, y = held_on()
        ladder(env, "--founder-ask", "ASK-1", "founder-decision", "outside: a third thing")
        out = ladder(env, "--resolve", "ASK-1")                   # by issue: the newest open, not y
        reset(env)
        at(env, 10)
        ladder(env, "--apply")
        check("lifecycle 6: a distinct ask gets its own id, and --resolve ISSUE resolves the newest, "
              "so the hold on the other ask stays",
              held is True and y and y != x and hold_flag() and held_on() == (True, y)
              and sum(1 for r in rows() if not r["resolved"]) == 1
              and next(r for r in rows() if r["id"] == y)["resolved"] is False, (y, out, rows()))
        p = subprocess.run([sys.executable, str(LADDER), "--resolve", "ASK-404"], env=env,
                           capture_output=True, text=True, timeout=60)
        check("lifecycle 7: --resolve with no open match says so and exits non-zero, never 'resolved'",
              p.returncode != 0 and "no open ask" in p.stdout + p.stderr and "resolved;" not in p.stdout,
              (p.returncode, p.stdout + p.stderr))
    finally:
        td.cleanup()


def _status_rows(env: dict) -> list:
    st = Path(env["CAP_LADDER_STATUS"])
    return [json.loads(l) for l in st.read_text().splitlines() if l.strip()] if st.exists() else []


def _founder_asks():
    import importlib.util
    spec = importlib.util.spec_from_file_location("fa_687", str(SCRIPTS / "founder_asks.py"))
    fa = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fa)
    return fa


# Every live path and outside writer cap-ladder.py can reach. Kept HERE, apart
# from the script's own list, so a script that drops one from its guard goes red.
LIVE_VARS = ("CAP_LADDER_STATE", "CAP_LADDER_STATUS", "CAP_LADDER_REPORT", "CAP_LADDER_BLOCKERS",
             "CAP_LADDER_ATTEMPTS", "CAP_LADDER_LINEAR_LOG", "CAP_LADDER_GH", "CAP_LADDER_SYNC",
             "KIPI_FOUNDER_NOTIFY_CMD", "CAP_LADDER_ALERT", "CAP_LADDER_FABLE", "CAP_LADDER_DRAFTER", "KIPI_LANES_DIR",
             "CAP_LADDER_ARM")


def case_review_687() -> None:
    """PR #687 review round 1 (ASK-4069), each finding pinned. Red on f5e58a54."""
    fa = _founder_asks()
    # major 1: a FOUNDER-DECISION with one sentence of reasoning past 300 chars.
    ask = ("spend: a paid seat on the vendor dashboard is required before this ticket can "
           "proceed, because the endpoint the Definition of Ready names is gated behind the paid tier "
           "and the free tier refuses it outright, so no attempt can verify the acceptance check "
           "without the seat, and three attempts have now failed for that single reason")
    line = f"DECISION: BLOCKED-ON FOUNDER-DECISION: {ask}\n"
    td, env = decision_world([RCA + line, RCA + line])
    out = ladder(env, "--apply")
    w = writes(env)
    rows = _status_rows(env)
    check("687 major 1: a 347-char FOUNDER-DECISION is accepted, never refused as free text",
          len(ask) > 301 and "free text" not in out and "refused" not in out, out)
    check("687 major 1: no sub-ticket is filed and the parent is not closed",
          not any(x["op"] in ("create", "state") for x in w), w)
    check("687 major 1: the whole ask reaches the status file and the hold is set",
          [r["ask"] for r in rows] == [ask] and ledger_row(env, "ASK-1").get("ladder_hold") is True, rows)
    td.cleanup()
    # The bound that remains: a runaway ask is clipped in storage, MARKED, and still
    # dedupes on its clipped text, so a re-cap never opens a second row.
    td, env = decision_world([RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: access: " + "x" * 3000 + "\n"])
    ladder(env, "--apply")
    rows = _status_rows(env)
    rendered, _ = fa.collect(None, {}, status=Path(env["CAP_LADDER_STATUS"]))
    out = ladder(env, "--founder-ask", "ASK-1", "founder-decision", "access: " + "x" * 3000)
    check("687 major 1: a runaway ask is held, clipped in storage, marked in the brief with its RCA, and dedupes",
          len(rows) == 1 and rows[0].get("clipped") is True and len(rows[0]["ask"]) < 3000
          and rendered and "[clipped" in rendered[0] and "rca-ASK-1" in rendered[0]
          and "already listed" in out and len(_status_rows(env)) == 1, (rows, rendered, out))
    td.cleanup()
    td, env = decision_world([RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: legal: sign the NDA\n",
                              RCA + "no decision here\n"])
    out = ladder(env, "--apply")
    check("687 major 1: a FOUNDER-DECISION of the wrong kind is refused by name, not as free text",
          "spend, access or outside" in out and "free text" not in out, out)
    td.cleanup()

    # major 2 (nonblocking): a held ticket closed in Linear takes its ask with it.
    for door in ("held loop", "caps loop"):
        td, env = decision_world([RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: spend: approve the 900 dollar plan\n"])
        ladder(env, "--apply")
        at(env, 4)
        edit_ticket(env, "ASK-1", state_type="canceled")
        if door == "caps loop":
            led(env, "record-capout", "ASK-1", "capped again, then canceled")
        ladder(env)                                                  # dry: writes nothing
        dry_open = [r for r in _status_rows(env) if not r["resolved"]]
        ladder(env, "--apply")
        rows = _status_rows(env)
        rendered = (fa.collect(None, {}, status=Path(env["CAP_LADDER_STATUS"])) or ([], None))[0]   # None is OFF: nothing open
        check(f"687 major 2 ({door}): a canceled held ticket's ask is resolved as moot, by the ladder, "
              "and the brief drops it; a dry run resolves nothing",
              len(dry_open) == 1 and len(rows) == 1 and rows[0]["resolved"] is True
              and "canceled" in rows[0].get("note", "") and "cap-ladder" in rows[0].get("resolved_by", "")
              and rendered == [], (dry_open, rows, rendered))
        td.cleanup()

    # Round 2 major (nonblocking): the third door. Event (b) releases a founder
    # hold with the ask still open (lifecycle 3 pins that), and the ticket then
    # closes. The held loop skipped the released row, so the ask outlived it.
    td, env = decision_world([RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: spend: approve the 900 dollar seat\n"])
    ladder(env, "--apply")
    at(env, 4)
    world(env, main_sha="m2", changed=["q-system/a.py"])
    released = "re-entered" in ladder(env, "--apply")
    world(env, changed=[])
    still_open = [r for r in _status_rows(env) if not r["resolved"]]
    edit_ticket(env, "ASK-1", state_type="completed")
    at(env, 5)
    ladder(env, "--apply")
    rows = _status_rows(env)
    rendered = (fa.collect(None, {}, status=Path(env["CAP_LADDER_STATUS"])) or ([], None))[0]   # None is OFF: nothing open
    check("687 round 2 major: a released founder hold keeps its ask while the ticket lives, "
          "and the ask is resolved as moot when the ticket closes",
          released and len(still_open) == 1 and len(rows) == 1 and rows[0]["resolved"] is True
          and "completed" in rows[0].get("note", "") and rendered == [], (released, still_open, rows, rendered))
    td.cleanup()
    # Round 3 major, and the class behind rounds 1 to 3 (RCA
    # rca-founder-ask-outlives-ticket-three-rounds-2026-11-09.md): a released row
    # re-caps, rung 5 answers CLOSE with evidence, the ladder closes the ticket
    # itself, and the new decision row carries no ask_id. And an ask the ladder
    # never made (--founder-ask, as #668 and #670 file them) whose ticket is canceled.
    td, env = decision_world([RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: spend: approve the 900 dollar seat\n",
                              RCA,
                              CLOSE_ANSWER])
    ladder(env, "--apply")
    at(env, 4)
    world(env, main_sha="m2", changed=["q-system/a.py"])
    ladder(env, "--apply")
    world(env, changed=[])
    closed = "CLOSE (Canceled" in finish_then_decide(env, 5, "ASK-1", "fifth cap")
    edit_ticket(env, "ASK-1", state_type="completed")
    ladder(env, "--founder-ask", "ASK-2", "founder-decision", "access: grant the vendor seat")
    edit_ticket(env, "ASK-2", state_type="canceled")
    at(env, 7)
    ladder(env, "--apply")
    rows = _status_rows(env)
    rendered = fa.collect(None, {}, status=Path(env["CAP_LADDER_STATUS"]))
    check("687 round 3 major: an ask dies with its ticket on every path: a decide CLOSE after a release, "
          "and an ask the ladder never made",
          closed and len(rows) == 2 and all(r["resolved"] for r in rows)
          and {r["issue"]: r.get("note", "") for r in rows} == {"ASK-1": "moot: ASK-1 is completed in Linear",
                                                                 "ASK-2": "moot: ASK-2 is canceled in Linear"}
          and rendered is None, (closed, rows, rendered))
    td.cleanup()

    # Round 4 (approved with nits), each pinned.
    td, env = decision_world([RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: spend: approve the 900 dollar seat\n"])
    p = subprocess.run([sys.executable, str(LADDER), "--founder-ask", "ASK-3", "founder-decision", "spend: x"],
                       env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    check("687 round 4 major: --founder-ask on a closed ticket is refused (exit 1) and lists nothing",
          p.returncode == 1 and "completed" in p.stderr and not _status_rows(env), (p.returncode, p.stdout + p.stderr))
    ladder(env, "--apply")
    at(env, 4)
    world(env, main_sha="m2", changed=["q-system/a.py"])
    ladder(env, "--apply")                                       # released, ask open
    world(env, changed=[])
    edit_ticket(env, "ASK-1", state_type="completed")
    at(env, 5)
    out = ladder(env, "--apply")
    st = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
    check("687 round 4 minor: a released row whose ticket closed leaves the state file",
          "ASK-1" not in st, st)
    check("687 round 4 nit: the run summary counts the asks the sweep resolved",
          "1 ask resolved as moot" in out, out)
    td.cleanup()

    # Round 2 minor: a FOUNDER-DECISION that names its kind but no ask says THAT.
    td, env = decision_world([RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: spend:\n",
                              RCA + "no decision here\n"])
    out = ladder(env, "--apply")
    td.cleanup()
    td, env = decision_world([RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: spend approve the seat\n",
                              RCA + "no decision here\n"])
    out2 = ladder(env, "--apply")
    td.cleanup()
    td, env = decision_world([RCA + "DECISION: BLOCKED-ON FOUNDER-DECISION: outside reach: email the vendor\n",
                              RCA + "no decision here\n"])
    out3 = ladder(env, "--apply")
    td.cleanup()
    check("687 rounds 2 and 3 minor: an allowed kind in the wrong form is refused for its form, "
          "never as 'no allowed kind' or 'no ask'",
          all("not in the form" in o for o in (out, out2, out3))
          and "no allowed kind" not in out + out2 + out3 and "but no ask" not in out + out2 + out3, (out, out2, out3))

    # minor 3: an absent status file is the registry's OFF signal, not an empty section.
    with tempfile.TemporaryDirectory() as td:
        got = fa.collect(None, {}, status=Path(td) / "never-written.jsonl")
        (Path(td) / "all-resolved.jsonl").write_text(json.dumps({"id": "A:1", "resolved": True}) + "\n")
        got2 = fa.collect(None, {}, status=Path(td) / "all-resolved.jsonl")
    check("687 minor 3 and round 3 minor: no status file, or nothing open, returns None (OFF)",
          got is None and got2 is None, (got, got2))

    # minor 4: the pytest guard keys on EVERY live path, not on CAP_LADDER_STATE alone.
    for var in LIVE_VARS:
        for verb in (["--founder-ask", "ASK-7", "founder-decision", "spend: x"], ["--apply"]):
            with tempfile.TemporaryDirectory() as td:
                env = make_world(Path(td))
                env.pop(var)
                env["PYTEST_CURRENT_TEST"] = "x"
                p = subprocess.run([sys.executable, str(LADDER), *verb], env=env, capture_output=True,
                                   text=True, timeout=60, stdin=subprocess.DEVNULL)
                touched = [str(x) for x in (Path(td) / ".local", Path(td) / ".config") if x.exists()]
                check(f"687 minor 4: under pytest with {var} unset, {verb[0]} is refused and writes no default path",
                      p.returncode == 4 and var in p.stderr and not touched and not log(env, "gh"),
                      (p.returncode, p.stdout + p.stderr, touched))
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        env["PYTEST_CURRENT_TEST"] = "x"
        p = subprocess.run([sys.executable, str(LADDER), "--founder-ask", "ASK-7", "founder-decision", "spend: x"],
                           env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        check("687 minor 4: with every live path redirected the guard lets the run through (it can pass)",
              p.returncode == 0 and "ask added" in p.stdout, p.stdout + p.stderr)

    # minor 5: --resolve records who answered, and the process context it ran in.
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        env.pop("CLAUDECODE", None)
        ladder(env, "--founder-ask", "ASK-1", "founder-decision", "spend: one")
        ladder(env, "--founder-ask", "ASK-2", "founder-decision", "spend: two")
        p1 = subprocess.run([sys.executable, str(LADDER), "--resolve", "ASK-1", "--by", "founder"], env=env,
                            capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        p2 = subprocess.run([sys.executable, str(LADDER), "--resolve", "ASK-2"], env=dict(env, CLAUDECODE="1"),
                            capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        by = {r["issue"]: r for r in _status_rows(env)}
        a, b = by.get("ASK-1", {}), by.get("ASK-2", {})
        check("687 minor 5: --resolve records --by and the context; an agent session is marked, a plain one is not",
              p1.returncode == 0 and p2.returncode == 0
              and a.get("resolved_by") == "founder" and (a.get("resolved_ctx") or {}).get("agent_env") == []
              and (a.get("resolved_ctx") or {}).get("tty") is False
              and b.get("resolved_by") == "unnamed" and "CLAUDECODE" in (b.get("resolved_ctx") or {}).get("agent_env", []),
              (a, b))


def case_owns() -> None:
    """ladder_owns() is the one rule pr-owner.py asks (ASK-3962), so it is pinned here."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("cl", str(LADDER))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "pr-reviews" / "codex").mkdir(parents=True)
        (Path(td) / "linear-worker-attempts.json").write_text(json.dumps({
            "ASK-1": {"capout": True}, "ASK-2": {"review_escalated_rework_pr7_abc": True},
            "ASK-5": {"ladder_hold": True}, "ASK-6": {"count": 1}}))
        (Path(td) / "pr-reviews" / "codex" / ".round-cap-o_r-pr-9").write_text("")
        got = {
            "capout": m.ladder_owns("o/r", 3, "sana/ask-1", td),
            "escalated on this PR": m.ladder_owns("o/r", 7, "sana/ask-2", td),
            "escalated on another PR": m.ladder_owns("o/r", 8, "sana/ask-2", td),
            "review cap (codex engine)": m.ladder_owns("o/r", 9, "sana/ask-7", td),
            "held": m.ladder_owns("o/r", 4, "sana/ask-5", td),
            "uncapped": m.ladder_owns("o/r", 5, "sana/ask-6", td),
            "suffix lane branch": m.ladder_owns("o/r", 3, "sana/ask-1-slug", td),
            "suffix lane, uncapped": m.ladder_owns("o/r", 5, "sana/ask-6-slug", td),
            "human branch": m.ladder_owns("o/r", 3, "fix/thing", td),
        }
    # A capped sana/<id>-<suffix> PR is the ladder's (PR #982 round 1, major 1):
    # rungs 1-3 act on it, so pr-owner.py must stand down on it too.
    want_owned = {"capout", "escalated on this PR", "review cap (codex engine)", "held", "suffix lane branch"}
    check("ladder_owns: owned exactly when a cap record or hold names this PR, never an uncapped or human branch",
          {k for k, v in got.items() if v} == want_owned and all(v.startswith("cap-ladder owns it") for k, v in got.items() if v),
          got)


def lane(env: dict, issue: str, until: str, agent: str = "sana-lane1") -> None:
    """A lane-mark.py marker, in the shape lane-mark.py start writes."""
    d = Path(env["KIPI_LANES_DIR"])
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{issue}.json").write_text(json.dumps(
        {"issue": issue, "agent": agent, "since": "2026-11-08T20:00:00Z", "pr": "10", "until": until}, indent=1))


def lane_world(td: str) -> dict:
    env = make_world(Path(td))
    env["KIPI_LANES_DIR"] = str(Path(td) / "lanes")
    led(env, "record-capout", "ASK-1", "hit the 3-round cap on PR #10")
    return env


def expired_lane_climbs(script: Path) -> bool:
    """An EXPIRED marker on a capped issue: rung 1 runs exactly as with no marker."""
    with tempfile.TemporaryDirectory() as td:
        if script != LADDER:
            shutil.copy(LEDGER, script.parent / "attempts-ledger.py")
            shutil.copy(SCRIPTS / "linear-sync.py", script.parent / "linear-sync.py")
        env = lane_world(td)
        lane(env, "ASK-1", "2026-11-09T04:00:00Z")          # 40 minutes before CAP_LADDER_NOW
        out = ladder(env, "--apply", script=script)
        gh, st = log(env, "gh"), json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
        return (not any(c[:2] in (["pr", "close"], ["pr", "create"]) for c in gh)
                and raised_prs(env) == [10]
                and any(c[:2] == ["requeue", "ASK-1"] for c in log(env, "sync"))
                and not ledger_row(env, "ASK-1").get("capout")
                and (st.get("ASK-1") or {}).get("rung") == 1 and "lane marker" not in out)


def case_lane_marker() -> None:
    # ASK-4395. 2026-11-10 12:40Z: ASK-4311 was capped and queued for rung 1, which
    # closes the PR on sana/<id>, opens a successor and requeues the ticket. Lane A
    # (sana-ask4311) held a live marker and was merging that PR (#717) with
    # --match-head-commit, so rung 1 would have broken the merge and stranded its
    # review history on a closed PR. The worker, the WIP release and ci-redrive read
    # the marker; the ladder did not.
    with tempfile.TemporaryDirectory() as td:
        env = lane_world(td)
        lane(env, "ASK-1", "2026-11-10T04:40:00Z")          # live: a day past CAP_LADDER_NOW
        for _ in range(3):
            led(env, "bump-attempt", "ASK-2", "no PR opened")
        dry = ladder(env, "--limit", "1")
        check("lane, dry: a live marker shows as the lane line, not as a planned rung",
              "sana-lane1" in dry and "[dry] ASK-1: would take rung" not in dry, dry)
        out = ladder(env, "--apply", "--limit", "1")
        gh, sync = log(env, "gh"), log(env, "sync")
        st = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
        w = json.loads((Path(td) / "gh-world.json").read_text())
        check("lane, live marker: the lane's PR is not closed and no successor opens",
              not any(c[:2] == ["pr", "close"] for c in gh)
              and not any(c[:2] == ["pr", "create"] and "sana/ask-1" in c for c in gh)
              and any(p["number"] == 10 and p["state"] == "OPEN" for p in w["o/r"]), gh)
        check("lane, live marker: no requeue, no comment, no RCA, the cap record is kept",
              not any("ASK-1" in c for c in sync) and not any("ASK-1" in c for c in log(env, "fable"))
              and ledger_row(env, "ASK-1").get("capout") is True, (sync, ledger_row(env, "ASK-1")))
        check("lane, live marker: the rung is not spent",
              (st.get("ASK-1") or {}).get("rung", 0) == 0 and not (st.get("ASK-1") or {}).get("handled"), st)
        lines = [l for l in out.splitlines() if "ASK-1" in l and "sana-lane1" in l]
        check("lane, live marker: exactly one log line, naming the lane agent and the marker's until",
              len(lines) == 1 and "2026-11-10T04:40:00Z" in lines[0], out)
        check("lane, live marker: a skipped issue does not use the run's limit (ASK-2 climbs at --limit 1)",
              any(c[:2] == ["requeue", "ASK-2"] for c in sync), out)

    check("lane, expired marker: rung 1 keeps the PR, clears, requeues and is spent, as with no marker",
          expired_lane_climbs(LADDER))
    # NEGATIVE SELF-TEST: a ladder that skips on the marker FILE, ignoring its
    # until, must turn the expired case red, or the case above proves nothing.
    with tempfile.TemporaryDirectory() as td:
        mut = Path(td) / "cap-ladder.py"
        src = LADDER.read_text()
        anchor = "return _sync().lane_marker(issue, now=now())"
        write_ladder_copy(mut, src.replace(anchor, 'return "lane marker file" if (Path(os.environ["KIPI_LANES_DIR"]) '
                                           '/ (issue + ".json")).exists() else ""', 1))
        check("lane mutant: the file-exists copy really differs from the ladder", anchor in src and mut.read_text() != src)
        check("lane mutant: a ladder that ignores the marker's until turns the expired case red",
              expired_lane_climbs(mut) is False)

    # PR #732 round 1, major: the marker was read once, then climb() spent up to
    # 600s in Fable before closing the PR. A lane started in that window lost it.
    with tempfile.TemporaryDirectory() as td:
        env = lane_world(td)
        Path(env["KIPI_LANES_DIR"]).mkdir()
        env["FAKE_FABLE_LANE"] = json.dumps({"path": str(Path(td) / "lanes/ASK-1.json"), "marker": {
            "issue": "ASK-1", "agent": "sana-late", "until": "2026-11-10T04:40:00Z"}})
        out = ladder(env, "--apply")
        gh, st = log(env, "gh"), json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
        check("lane, marker lands mid-RCA (rung 1): the PR is not closed, nothing opens or requeues, rung unspent",
              log(env, "fable") and not any(c[:2] in (["pr", "close"], ["pr", "create"]) for c in gh)
              and not any(c[:2] == ["requeue", "ASK-1"] for c in log(env, "sync"))
              and ledger_row(env, "ASK-1").get("capout") is True and not (st.get("ASK-1") or {}).get("rung")
              and "sana-late" in out, (out, gh))
        rep = json.loads(Path(env["CAP_LADDER_REPORT"]).read_text())["rows"]
        check("lane, marker lands mid-RCA: the report names the lane as what the issue waits on (PR #732 round 2)",
              any(r["issue"] == "ASK-1" and "sana-late" in (r.get("waiting_on") or "") for r in rep), rep)
    td, env = decision_world([CLOSE_ANSWER])
    try:
        env["KIPI_LANES_DIR"] = str(Path(td.name) / "lanes")
        Path(env["KIPI_LANES_DIR"]).mkdir()
        env["FAKE_FABLE_LANE"] = json.dumps({"path": str(Path(td.name) / "lanes/ASK-1.json"), "marker": {
            "issue": "ASK-1", "agent": "sana-late", "until": "2026-11-14T04:40:00Z"}})
        out = ladder(env, "--apply")
        st = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
        check("lane, marker lands mid-decision (rung 5): no close, no state change, rung unspent",
              log(env, "fable") and not writes(env) and not log(env, "sync")
              and (st.get("ASK-1") or {}).get("rung") == 4 and "sana-late" in out, (out, writes(env)))
    finally:
        td.cleanup()

    # A held ticket's re-entry opens a PR and requeues too: same rule.
    td, env = decision_world([RCA + "DECISION: BLOCKED-ON ASK-50\n"])
    try:
        env["KIPI_LANES_DIR"] = str(Path(td.name) / "lanes")
        ladder(env, "--apply")
        reset(env)
        at(env, 4)
        edit_ticket(env, "ASK-50", state_type="completed")
        lane(env, "ASK-1", "2026-11-14T04:40:00Z")          # live through day 4, expired by day 6
        out = ladder(env, "--apply")
        check("lane, held ticket: its event does not re-enter it while a lane holds it",
              not any(c[:2] == ["requeue", "ASK-1"] for c in log(env, "sync"))
              and not any(c[:2] == ["pr", "create"] for c in log(env, "gh"))
              and ledger_row(env, "ASK-1").get("ladder_hold") is True and "sana-lane1" in out, out)
        at(env, 6)
        out = ladder(env, "--apply")
        check("lane, held ticket: once the marker expires the same event re-enters it",
              any(c[:2] == ["requeue", "ASK-1"] for c in log(env, "sync")) and "re-entered" in out, out)
    finally:
        td.cleanup()


def held_stays_quiet(script: Path) -> bool:
    """A BLOCKED-ON ticket with nothing changed, 7 days later: quiet or not."""
    td, env = decision_world([RCA + "DECISION: BLOCKED-ON ASK-50\n"])
    try:
        if script != LADDER:
            # The ladder loads linear-sync.py from its own dir for the lane rule (ASK-4395).
            shutil.copy(LEDGER, script.parent / "attempts-ledger.py")
            shutil.copy(SCRIPTS / "linear-sync.py", script.parent / "linear-sync.py")
        ladder(env, "--apply", script=script)
        reset(env)
        at(env, 10)
        ladder(env, "--apply", script=script)
        return not log(env, "sync")
    finally:
        td.cleanup()


# The three rung 1-3 returns that leave the cap for the next run (ASK-5849).
# Each one comes AFTER rca() spent a Fable session and posted a Linear comment.
# PR #906 moved the ladder to every 2 h, and none of them stamped last_at, so a
# stuck ticket paid for twelve RCAs a day instead of one.
# ASK-7787: a rung no longer closes the open PR or opens a successor, so the
# "close fails" and "successor fails" returns are gone; opening from a branch with
# no open PR is the one rung 1-3 retry left.
RETRY_PATHS = {
    "no PR, open fails": {"create_fails": True, "o/r": []},
}


def retry_stamps(script: Path = LADDER, only: str = "") -> dict:
    """{path: (stamped, retried_next_run)} for each retry return."""
    out = {}
    for name, faults in RETRY_PATHS.items():
        if only and name != only:
            continue
        with tempfile.TemporaryDirectory() as td:
            env = make_world(Path(td))
            world(env, **faults)
            led(env, "record-capout", "ASK-1", "hit the 3-round cap on PR #10")
            first = ladder(env, "--apply", script=script)
            state = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()) if Path(env["CAP_LADDER_STATE"]).exists() else {}
            row = state.get("ASK-1") or {}
            stamped = (row.get("last_at") == env["CAP_LADDER_NOW"] and bool(row.get("handled"))
                       and int(row.get("rung", 0)) == 0 and "retries" in first)
            rep = Path(env["CAP_LADDER_REPORT"])
            rows = json.loads(rep.read_text()) if rep.exists() else {}
            rows = rows.get("rows", rows) if isinstance(rows, dict) else rows
            out[name + " report"] = any(isinstance(x, dict) and x.get("decision") == "RETRY" and x.get("red")
                                        for x in (rows if isinstance(rows, list) else []))
            reset(env)
            env["CAP_LADDER_NOW"] = "2026-11-09T06:40:00+00:00"     # the next 2 h run
            ladder(env, "--apply", script=script)
            retried = any(c[:2] == ["--kind", "rca"] for c in log(env, "fable"))
            out[name] = (stamped, retried)
    return out


def no_pr_runs(faults=(), runs: int = 4, linear_away=(), merge_at: int = 99, no_ledger=(), **facts) -> list:
    """ASK-2 at its attempts cap with no PR, a run every 2 h: (its lines, model calls, failures it reports) per run."""
    import datetime
    out, at = [], datetime.datetime(2026, 11, 9, 4, 40, tzinfo=datetime.timezone.utc)
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        for i in range(runs):
            env["CAP_LADDER_NOW"] = (at + datetime.timedelta(hours=2 * i)).isoformat()
            env["CAP_LADDER_LINEAR_FAIL"] = "state" if i in linear_away else ""
            reset(env)
            merged = [{"number": 9, "title": "x (ASK-2)", "headRefName": "sana/ask-2", "baseRefName": "main",
                       "mergedAt": (at + datetime.timedelta(hours=2 * merge_at - 1)).isoformat()}]
            world(env, **{"o/r": [], "compare_fails": i in faults, "merged": {"o/r": merged if i >= merge_at else []}, **facts})
            if int(ledger_row(env, "ASK-2").get("count") or 0) < 3:
                for _ in range(3):
                    led(env, "bump-attempt", "ASK-2", "no PR opened")
                # The ledger stamps real seconds: on a fast machine two caps got one stamp and read as one cap.
                book = Path(env["CAP_LADDER_ATTEMPTS"])
                rows = json.loads(book.read_text())
                rows["ASK-2"]["last"] = env["CAP_LADDER_NOW"]
                book.write_text(json.dumps(rows))
            lock = Path(env["CAP_LADDER_ATTEMPTS"] + ".lock")
            lock.touch()
            lock.chmod(0 if i in no_ledger else 0o644)
            text = ladder(env, "--apply")
            out.append((" ".join(l for l in text.splitlines() if "ASK-2:" in l), len(log(env, "fable")),
                        int((re.findall(r"job-effect: .* failed=(\d+)", text) or ["-1"])[-1])))
    return out


def case_no_pr_goes_on() -> None:
    """One HTTP 502 left a ticket with no PR at its cap for ever: no head can move there (ASK-3829)."""
    got = no_pr_runs(faults=(1,), runs=5)
    check("no PR: after one GitHub fault rungs 1, 2, 3 and finish are all taken",
          [n for n in (1, 2, 3, 4) if any(f"rung {n} (" in row[0] and "taken" in row[0] for row in got)] == [1, 2, 3, 4])
    got = no_pr_runs(faults=range(6), runs=9)
    check("no PR: GitHub away for six runs pays three RCAs, not six", [row[1] for row in got] == [1, 1, 1, 0, 0, 0, 1, 1, 1])
    check("no PR: and the rung is taken when GitHub is back", "rung 1 (rca) taken" in got[6][0])
    check("no PR: a run after the fault reports no failure", [row[2] for row in got] == [1] * 6 + [0] * 3)
    got = [row[0] for row in no_pr_runs(runs=20)]
    asked = [i for i, said in enumerate(got) if "two unusable decision answers" in said]
    check(f"no PR: an unusable decision is asked again after 20 h, not each run ({asked})", asked == [6, 16])
    got = no_pr_runs(runs=11, linear_away=range(6, 10), fable={"ASK-2": [CLOSE_ANSWER]})
    check("no PR: a CLOSE Linear did not take is kept, tried each run and pays one model",
          [row[1] for row in got[6:]] == [1, 0, 0, 0, 0] and "CLOSE (" in got[10][0] and got[10][2] == 0)
    got = no_pr_runs(runs=12, merge_at=6)
    check("no PR: after a merge the second climb reports no failure", "rung 4 (finish) taken" in got[11][0]
          and [row[2] for row in got] == [0] * 12)
    got = no_pr_runs(runs=14, linear_away=(6,), merge_at=7, fable={"ASK-2": [CLOSE_ANSWER]})
    check("no PR: a CLOSE of the climb before a merge is dropped, decide is asked again",
          "rung 1 (rca) taken" in got[7][0] and "CLOSE (" in got[13][0] and got[13][1] == 1)
    got = no_pr_runs(runs=18, no_ledger=range(6, 18), fable={"ASK-2": [CLOSE_ANSWER]})
    check("no PR: a decision that could not be applied is paid once in 20 h",
          "could not record its reason flag" in got[6][0] and [i for i in range(6, 18) if got[i][1]] == [6, 16])


def case_retry_stamp() -> None:
    res = retry_stamps()
    for name in RETRY_PATHS:
        check(f"retry ({name}): the run's report carries a red RETRY row", res.pop(name + " report", False))
    for name, (stamped, retried) in res.items():
        check(f"retry ({name}): the run stamps last_at and handled, rung unspent", stamped)
        check(f"retry ({name}): the next run retries with no clock in the way", retried)
    # One mutant per retry return: drop that path's stamp and its case must go red.
    anchors = {"no PR, open fails": "rung {r} could not open a PR from"}
    src = LADDER.read_text()
    stamp = "mark_handled(state, issue, row, sigs)\n"

    def copy_run(text: str, name: str) -> tuple:
        # The copy keeps the repo layout: rung 0 loads ticket_step0.py from beside
        # the ladder, and that reads improve_ground.py from the repo root.
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "q-system/.q-system/scripts"
            d.mkdir(parents=True)
            write_ladder_copy(d / "cap-ladder.py", text)
            for f in ("attempts-ledger.py", "linear-sync.py", "ticket_step0.py", "code_ask.py", "code_list.py"):
                shutil.copy(SCRIPTS / f, d / f)
            (Path(td) / "plugins").symlink_to(SCRIPTS.parent.parent.parent / "plugins")
            return retry_stamps(d / "cap-ladder.py", only=name)[name]

    control = copy_run(src, "no PR, open fails")
    check("mutant control: an unmutated copy is green on the same setup", control == (True, True), control)
    for name, anchor in anchors.items():
        i = src.index(anchor)
        j = src.index(stamp, i)          # the stamp follows the row's enter() now
        mut = src[:j] + "pass\n" + src[j + len(stamp):]
        stamped, retried = copy_run(mut, name)
        check(f"mutant ({name}): dropping that one stamp turns its case red",
              j - i < 900 and not stamped and retried, (j - i, stamped, retried))


def fleet_refusal_world(tmp: Path, pairs: list) -> dict:
    env = make_world(tmp)
    fx = Path(env["CAP_LADDER_LINEAR_FIXTURE"])
    tickets = json.loads(fx.read_text())
    for issue, _ in pairs:
        tickets[issue] = {"state_type": "backlog", "labels": ["owner:sana"],
                          "project": "kipi-system", "title": f"work {issue}", "description": "d"}
    tickets["ASK-9000"] = {"state_type": "backlog", "labels": ["owner:sana"],
                           "project": "kipi-system", "title": "fleet refusal", "description": "d"}
    fx.write_text(json.dumps(tickets))
    log = Path(env["CAP_LADDER_WORKER_LOG"])
    log.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for n, (issue, check) in enumerate(pairs):
        ts = f"2026-11-09T04:{10 + n:02d}:00Z"
        lines.append(f"🥊 {check}: refusing the commit")
        lines.append(f"{ts} WARN: {issue}: the commit of the runner's edits was refused "
                     f"(see {log}); edits left in /tmp/{issue}")
    log.write_text("\n".join(lines) + "\n")
    return env


def case_fleet_refusal(script: Path = LADDER) -> bool:
    bad = []

    def pin(name, cond, detail=""):
        if script == LADDER:
            check(name, cond, detail)
        if not cond:
            bad.append(name)

    with tempfile.TemporaryDirectory() as td:
        env = fleet_refusal_world(Path(td), [("ASK-1", "linear-identity"),
                                             ("ASK-2", "linear-identity"),
                                             ("ASK-3", "linear-identity")])
        out = ladder(env, "--fixture", "--apply", script=script)
        state = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
        held = {i: (state.get(i) or {}).get("decision", {}).get("target") for i in ("ASK-1", "ASK-2", "ASK-3")}
        alerts = log(env, "fleet-alert")
        ladder(env, "--apply", script=script)
        alerts_after = log(env, "fleet-alert")
        pin("fleet refusal: one alert-to-linear ticket for the shared check",
            len(alerts) == 1 and "linear-identity" in alerts[0][0]
            and len(alerts_after) == 1, (alerts, alerts_after))
        pin("fleet refusal: all 3 tickets are held BLOCKED-ON that one ticket",
            held == {"ASK-1": "ASK-9000", "ASK-2": "ASK-9000", "ASK-3": "ASK-9000"}
            and all(ledger_row(env, i).get("ladder_hold") is True for i in held), (held, out[-400:]))
        pin("fleet refusal: no rung, no RCA, no ticket created, parent not completed",
            "rung 0 (fleet-refusal)" in out and not log(env, "fable")
            and not any(w["op"] == "create" for w in writes(env))
            and not any(w["op"] == "state" for w in writes(env)), (out[-400:], writes(env)))
        pin("fleet refusal: each ticket is related to the one fleet ticket",
            {tuple(w[k] for k in ("blocker", "blocked")) for w in writes(env) if w["op"] == "relate"}
            == {("ASK-9000", "ASK-1"), ("ASK-9000", "ASK-2"), ("ASK-9000", "ASK-3")}, writes(env))
    with tempfile.TemporaryDirectory() as td:
        env = fleet_refusal_world(Path(td), [("ASK-1", "linear-identity"),
                                             ("ASK-2", "linear-identity")])
        out = ladder(env, "--fixture", "--apply", script=script)
        pin("fleet refusal: 1-2 tickets on one check climb as today, no fleet ticket",
            not log(env, "fleet-alert") and bool(log(env, "fable"))
            and not any((json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get(i) or {}).get("held")
                        for i in ("ASK-1", "ASK-2")), (out[-400:], log(env, "fable")))
    with tempfile.TemporaryDirectory() as td:
        env = fleet_refusal_world(Path(td), [("ASK-1", "linear-identity"),
                                             ("ASK-2", "linear-identity"),
                                             ("ASK-3", "linear-identity"),
                                             ("ASK-4", "verify")])
        with open(env["CAP_LADDER_WORKER_LOG"], "a") as fh:
            for n in range(2):
                fh.write(f"🥊 verify: refusing the commit\n"
                         f"2026-11-09T04:{20 + n:02d}:00Z WARN: ASK-4: the commit of the runner's "
                         f"edits was refused (see {env['CAP_LADDER_WORKER_LOG']}); edits left in /tmp/ASK-4\n")
        out = ladder(env, "--fixture", "--apply", script=script)
        state = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
        relates = {tuple(w[k] for k in ("blocker", "blocked")) for w in writes(env) if w["op"] == "relate"}
        pin("fleet refusal: a ticket refused by a different check climbs on its own, never on the fleet ticket",
            (state.get("ASK-4") or {}).get("decision", {}).get("target") != "ASK-9000"
            and not (state.get("ASK-4") or {}).get("held", False)
            and len(log(env, "fleet-alert")) == 1
            and ("ASK-9000", "ASK-4") not in relates
            and "ASK-4: rung 0 (fleet-refusal)" not in out, (out[-400:], state.get("ASK-4")))
    return not bad


def case_mutant() -> None:
    check("fleet refusal: the rung-0 case passes on the real ladder", case_fleet_refusal() is True)
    with tempfile.TemporaryDirectory() as td:
        mut = Path(td) / "cap-ladder.py"
        src = LADDER.read_text()
        write_ladder_copy(mut, src.replace('(["clear-capout", issue], ', '(', 1))
        check("mutant: the copy really differs from the ladder", mut.read_text() != src)
        shutil.copy(LEDGER, Path(td) / "attempts-ledger.py")
        shutil.copy(SCRIPTS / "linear-sync.py", Path(td) / "linear-sync.py")   # the lane rule, ASK-4395
        check("mutant: a ladder that skips clear-capout turns rung 1 red", case_rungs(script=mut) is False)
    with tempfile.TemporaryDirectory() as td:
        mut = Path(td) / "cap-ladder.py"
        src = LADDER.read_text()
        anchor = '        return "(d) the worker\'s model config changed"\n    return ""'
        write_ladder_copy(mut, src.replace(anchor, anchor[:-len('return ""')] + 'return "(t) seven days passed"', 1))
        check("mutant 2: the time-based copy really differs", mut.read_text() != src)
        check("mutant 2: a ladder that re-enters by age turns the no-timed-retry case red",
              held_stays_quiet(LADDER) is True and held_stays_quiet(mut) is False)
    with tempfile.TemporaryDirectory() as td:
        mut = Path(td) / "cap-ladder.py"
        src = LADDER.read_text()
        write_ladder_copy(mut, src.replace("FLEET_MIN_TICKETS = 3", "FLEET_MIN_TICKETS = 1", 1))
        check("mutant 3: the threshold copy really differs", mut.read_text() != src)
        shutil.copy(LEDGER, Path(td) / "attempts-ledger.py")
        shutil.copy(SCRIPTS / "linear-sync.py", Path(td) / "linear-sync.py")
        check("mutant 3: a ladder that calls two tickets a fleet turns the threshold case red",
              case_fleet_refusal(script=mut) is False)
    with tempfile.TemporaryDirectory() as td:
        mut = Path(td) / "cap-ladder.py"
        src = LADDER.read_text()
        anchor = "    fleet_checks = {issue: check for check, issues in active.items() for issue in issues}\n"
        fallback = ("    dominant = max(active, key=lambda check: len(active[check]), default=\"\")\n"
                    "    for issue, count in worker_refusal_scan(worker_log)[1].items():\n"
                    "        if issue in caps and issue not in fleet_checks and dominant and count >= FLEET_MIN_TICKETS:\n"
                    "            fleet_checks[issue] = dominant\n")
        write_ladder_copy(mut, src.replace(anchor, anchor + fallback, 1))
        check("mutant 4: the cross-check assignment copy really differs", mut.read_text() != src)
        shutil.copy(LEDGER, Path(td) / "attempts-ledger.py")
        shutil.copy(SCRIPTS / "linear-sync.py", Path(td) / "linear-sync.py")
        check("mutant 4: holding a ticket on a different check's fleet ticket turns the mixed-check case red",
              case_fleet_refusal(script=mut) is False)


# The cases run in threads (ASK-4264): the file spawns about 400 child pythons, every
# case builds its own temp world, and one after the other they outgrew the gate's 60 s.
# What is checked is that they still overlap, never the seconds. The 120 s bound that
# stood here measured the load of the Mac: on 2026-12-24 it was red for this file AND for
# main's at load 30 to 45, green on GitHub, and two readers of PR 1508 ran out of time on it
# (ASK-3829). The limit in seconds is the manifest's timeout_s, which the gate enforces.
# One after the other the cases' times add up to the wall time, at any load: overlap 1.
MIN_OVERLAP = 2.0


def case_founder_asks_reach_chief() -> None:
    """Founder 2026-11-12: an ask in the status file must reach him through chief's
    phone gate, not only through /q-morning (he does not open it).

    PR #778 RCA rca-founder-ask-send-three-rounds-2026-11-12.md: --founder-ask only
    RECORDS; `--send-asks` (and the nightly run) is the one sender."""
    def sent(env):
        f = Path(env["W"]) / "notify.log"
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []

    def rows(env):
        return {r["issue"]: r for r in _status_rows(env)}

    def ask(env, issue, text):
        return subprocess.run([sys.executable, str(LADDER), "--founder-ask", issue, "founder-decision", text],
                              env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)

    def send(env):
        return subprocess.run([sys.executable, str(LADDER), "--send-asks"], env=env, capture_output=True,
                              text=True, timeout=60, stdin=subprocess.DEVNULL)
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        p = ask(env, "ASK-1", "access: grant the seat")
        check("founder-asks: recording never calls the notify path; the ask is listed and unsent",
              p.returncode == 0 and sent(env) == [] and "ASK-1" in rows(env) and not rows(env)["ASK-1"].get("notified_at"),
              (p.returncode, sent(env), p.stdout + p.stderr))
        p = send(env)
        s1 = sent(env)
        check("founder-asks: one send is one call to the notify path, a phone line naming no ticket, then stamped",
              p.returncode == 0 and len(s1) == 1 and s1[0] == "1 decision waiting for you." and rows(env)["ASK-1"].get("notified_at"), (s1, p.stdout))
        import importlib.util as _iu
        _sp = _iu.spec_from_file_location("capl_detail", str(LADDER))
        _m = _iu.module_from_spec(_sp)
        _sp.loader.exec_module(_m)
        det = _m.founder_ask_detail(list(rows(env).values()))
        check("founder-asks: the detail saved to his app Chat carries the ask and the command that releases it",
              "access: grant the seat" in det and "--resolve" in det, det)
        ask(env, "ASK-1", "access: grant the seat")   # same ask again
        send(env)
        ladder(env, "--apply")                          # the nightly run
        check("founder-asks: a second send and the nightly run send nothing for a sent ask", len(sent(env)) == 1, sent(env))
        ask(env, "ASK-2", "spend: two")
        check("founder-asks: a later ask is recorded and still sends nothing until a send runs", len(sent(env)) == 1, sent(env))
        send(env)
        s2 = sent(env)
        check("founder-asks: a later ask sends only itself, never the sent one again",
              len(s2) == 2 and s2[1] == "1 decision waiting for you.", s2)
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        ask(env, "ASK-1", "spend: one")
        ladder(env, "--resolve", "ASK-1", "--by", "founder")
        send(env)
        check("founder-asks: a resolved ask sends nothing", sent(env) == [], sent(env))
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        ask(env, "ASK-2", "spend: two")     # ASK-2 is open here
        (Path(td) / "linear.json").write_text(json.dumps(
            {"ASK-2": {"state_type": "canceled", "labels": ["owner:sana"], "project": "kipi-system",
                       "title": "t", "description": "d"}}))
        ladder(env, "--apply")                       # sweep resolves it as moot BEFORE the send
        check("founder-asks: an ask whose ticket closed is resolved as moot and not sent",
              rows(env)["ASK-2"].get("resolved") and sent(env) == [], (rows(env), sent(env)))
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        (Path(td) / "notify.mode").write_text("nodetail")
        ask(env, "ASK-1", "spend: one")
        p = send(env)
        check("founder-asks: delivered with the detail NOT saved leaves the ask unsent",
              len(sent(env)) == 1 and not rows(env)["ASK-1"].get("notified_at") and "did not save the detail" in p.stdout, (p.stdout, sent(env)))
        (Path(td) / "notify.mode").write_text("")
        send(env)
        check("founder-asks: the next send retries it and stamps it only then",
              len(sent(env)) == 2 and rows(env)["ASK-1"].get("notified_at"), sent(env))
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        (Path(td) / "notify.mode").write_text("hang")
        ask(env, "ASK-1", "spend: x")
        sender = subprocess.Popen([sys.executable, str(LADDER), "--send-asks"], env=env, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        deadline = time.monotonic() + 5
        while not sent(env) and time.monotonic() < deadline:     # the sender is inside the hung call
            time.sleep(0.1)
        t0 = time.monotonic()
        p = ask(env, "ASK-2", "spend: y")
        took = time.monotonic() - t0
        ladder(env, "--resolve", "ASK-1", "--by", "founder")      # nor does a resolve wait on it
        took2 = time.monotonic() - t0
        sender.wait(timeout=60)
        check("founder-asks: a recorder and a resolve running while chief hangs are not held and are recorded",
              bool(sent(env)) and p.returncode == 0 and took < 4 and took2 < 4 and "ASK-2" in rows(env), (sent(env), p.returncode, took, took2))
    for mode in ("fail", "boom"):
        with tempfile.TemporaryDirectory() as td:
            env = make_world(Path(td))
            (Path(td) / "notify.mode").write_text(mode)
            p = ask(env, "ASK-1", "spend: x")
            check(f"founder-asks: notify mode {mode}: recording succeeds, exit 0, unsent",
                  p.returncode == 0 and not rows(env)["ASK-1"].get("notified_at") and not rows(env)["ASK-1"].get("resolved"),
                  (p.returncode, p.stdout + p.stderr))
            send(env)
            al = Path(td) / "alert.log"
            check(f"founder-asks: notify mode {mode}: a failed --send-asks stays unsent and files nothing (the nightly run speaks)",
                  not rows(env)["ASK-1"].get("notified_at") and not al.exists(), al.read_text() if al.exists() else "")
            ladder(env, "--apply")
            check(f"founder-asks: notify mode {mode}: a failed nightly send files ONE line to Sana",
                  al.exists() and len(al.read_text().splitlines()) == 1 and "unsent" in al.read_text(), al.read_text() if al.exists() else "")
            (Path(td) / "notify.mode").write_text("")
            ladder(env, "--apply")
            check(f"founder-asks: nightly success files nothing more", len(al.read_text().splitlines()) == 1, al.read_text())
            check(f"founder-asks: after {mode} the nightly run retries it and stamps it only then",
                  rows(env)["ASK-1"].get("notified_at") and len(sent(env)) == 3, sent(env))
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        ask(env, "ASK-1", "spend: one")
        ask(env, "ASK-2", "spend: two")
        check("founder-asks: N asks recorded, nothing sent yet", sent(env) == [], sent(env))
        out = ladder(env)
        check("founder-asks: a dry run names the count and sends nothing",
              "[dry] founder asks: would send 2" in out and sent(env) == []
              and not any(r.get("notified_at") for r in _status_rows(env)), out)
        send(env)
        check("founder-asks: N asks recorded then one send is exactly ONE message",
              sent(env) == ["2 decisions waiting for you."] and all(r.get("notified_at") for r in _status_rows(env)), sent(env))


def case_step0(script: Path = LADDER) -> None:
    """Rung 0 (ASK-5802): founder 2026-11-26, "chekcing if the ticket should
    exist should be step 0". A STOP IS A LABEL, NEVER A CANCEL (founder
    decision on ASK-5802, 2026-11-27; rca-ask5802-five-rounds-step0-cancel-
    2026-11-27.md): a capped ticket asking to build an existing file gets one
    comment naming the file and the label step0:already-built, before the rung
    1 RCA is paid for. Nothing is canceled and no PR closes. The label holds
    it; removing the label lets rung 1 run. A broken check stops nothing. The
    title carries improve_ground.py's own already-built key."""
    built = "Build review-tier.py for risk-scored auto-merge"
    label = ["label", "ASK-1", "step0:already-built"]

    def comments(env):
        return [c for c in log(env, "sync") if c[0] == "progress" and "looks already built" in c[2]]

    def destroyed(env):
        return (any(w.get("op") == "state" for w in writes(env))
                or any("close" in c for c in log(env, "gh")))

    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        edit_ticket(env, "ASK-1", title=built)
        led(env, "record-capout", "ASK-1", "hit the 3-round cap on PR #10")
        out = ladder(env, script=script)
        check("step0: a dry run says rung 0 would label it and names the file, and writes nothing",
              "would label it step0:already-built" in out and "review-tier.py" in out
              and not writes(env) and not log(env, "sync"), out[-400:])
        out = ladder(env, "--apply", script=script)
        check("step0: a match adds the label and one comment naming the file, before any RCA",
              label in log(env, "sync") and len(comments(env)) == 1 and "review-tier.py" in comments(env)[0][2]
              and not any(c[:2] == ["--kind", "rca"] for c in log(env, "fable")), (out[-300:], log(env, "sync")))
        check("step0: a match cancels nothing and closes no PR",
              not destroyed(env) and "nothing canceled" in out, (writes(env), log(env, "gh")))
        check("step0: the label spends no rung, and the flag records that it landed",
              ledger_row(env, "ASK-1").get("step0_labelled") and "no rung spent" in out,
              ledger_row(env, "ASK-1"))
        # The label is on: rung 0 holds, no second comment, no RCA.
        reset(env)
        edit_ticket(env, "ASK-1", labels=["owner:sana", "step0:already-built"])
        out = ladder(env, "--apply", script=script)
        check("step0: while the label is on, the ticket is held: no comment, no RCA, no write",
              "held by its step0:already-built label" in out and not log(env, "sync")
              and not log(env, "fable") and not writes(env), out[-300:])
        # Removing the label is the undo: step 0 stands down and rung 1 runs.
        reset(env)
        edit_ticket(env, "ASK-1", labels=["owner:sana"])
        out = ladder(env, "--apply", script=script)
        check("step0: a removed label lets the ticket through: step 0 stands down, rung 1 RCA runs, no relabel",
              "stands down" in out and any(c[:2] == ["--kind", "rca"] for c in log(env, "fable"))
              and label not in log(env, "sync") and not comments(env), (out[-300:], log(env, "sync")))
    with tempfile.TemporaryDirectory() as td:
        # No match: rung 0 writes nothing and rung 1 runs as for any cap.
        env = make_world(Path(td))
        edit_ticket(env, "ASK-1", title="usage-pacer.py usage_pct() crashes on TimeoutExpired")
        led(env, "record-capout", "ASK-1", "hit the 3-round cap on PR #10")
        out = ladder(env, "--apply", script=script)
        check("step0: no match passes: no label, no step-0 comment, rung 1 runs",
              label not in log(env, "sync") and not comments(env)
              and any(c[:2] == ["--kind", "rca"] for c in log(env, "fable")), out[-300:])
    with tempfile.TemporaryDirectory() as td:
        # A legacy step-0 capout (the worker wrote one before this rule) that
        # still matches: the label replaces it, so one undo is enough.
        env = make_world(Path(td))
        edit_ticket(env, "ASK-1", title=built)
        led(env, "record-capout", "ASK-1", "step 0: already built")
        out = ladder(env, "--apply", script=script)
        check("step0: a legacy step-0 capout that still matches is labelled and its capout released",
              label in log(env, "sync") and not ledger_row(env, "ASK-1").get("capout") and not destroyed(env),
              (out[-300:], ledger_row(env, "ASK-1")))
    with tempfile.TemporaryDirectory() as td:
        # Round 2, finding 1: a step-0 capout that step 0 no longer stops (the
        # title changed) is released, never climbed into a paid RCA.
        env = make_world(Path(td))
        led(env, "record-capout", "ASK-1", "step 0: already built: q-system/.q-system/scripts/review-tier.py")
        out = ladder(env, "--apply", script=script)
        check("step0: a step-0 capout step 0 no longer stops is released: no RCA, no PR touched, no comment",
              not log(env, "fable") and not any("close" in c for c in log(env, "gh")) and not log(env, "sync")
              and not ledger_row(env, "ASK-1").get("capout") and "released" in out,
              (out[-300:], ledger_row(env, "ASK-1")))
    with tempfile.TemporaryDirectory() as td:
        # A failed label write leaves no label and no flag; the next run retries
        # the label without a second comment.
        env = make_world(Path(td))
        (Path(td) / "badlabel").write_text(
            "import json, os, sys\n"
            "open(os.environ['W'] + '/sync.log', 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "sys.exit(1 if sys.argv[1] == 'label' and os.path.exists(os.environ['W'] + '/labelfail') else 0)\n")
        (Path(td) / "labelfail").write_text("")
        env["CAP_LADDER_SYNC"] = f"{sys.executable} {td}/badlabel"
        edit_ticket(env, "ASK-1", title=built)
        led(env, "record-capout", "ASK-1", "hit the 3-round cap on PR #10")
        out = ladder(env, "--apply", script=script)
        check("step0: a failed label is RED, sets no flag, cancels nothing, spends no RCA",
              "label did not land" in out and not ledger_row(env, "ASK-1").get("step0_labelled")
              and not destroyed(env) and not log(env, "fable"), (out[-300:], ledger_row(env, "ASK-1")))
        (Path(td) / "labelfail").unlink()
        at(env, 1)
        out = ladder(env, "--apply", script=script)
        check("step0: the retry lands the label and posts no second comment",
              log(env, "sync").count(label) == 2 and len(comments(env)) == 1
              and ledger_row(env, "ASK-1").get("step0_labelled"), (out[-300:], log(env, "sync")))
    with tempfile.TemporaryDirectory() as td:
        # --issue (founder 2026-11-27, no waits for a time of day) runs the same
        # loop for one ticket and touches no other cap.
        env = make_world(Path(td))
        edit_ticket(env, "ASK-1", title=built)
        led(env, "record-capout", "ASK-1", "hit the 3-round cap on PR #10")
        led(env, "record-capout", "ASK-2", "hit the 3-round cap")
        out = ladder(env, "--issue", "ASK-1", "--apply", script=script)
        check("step0: --issue labels the built ticket now, cancels nothing, spends no RCA",
              label in log(env, "sync") and not destroyed(env) and not log(env, "fable"), out[-300:])
        check("step0: --issue leaves every other cap and writes no nightly report",
              ledger_row(env, "ASK-2").get("capout") is True
              and not any("ASK-2" in c for c in log(env, "sync"))
              and not Path(env["CAP_LADDER_REPORT"]).exists(), ledger_row(env, "ASK-2"))
    for guard in ("lane", "live"):
        with tempfile.TemporaryDirectory() as td:
            # PR #893 round 3, finding 1: a lane or a live converge run holds rung 0.
            env = make_world(Path(td))
            env["KIPI_LANES_DIR"] = str(Path(td) / "lanes")
            if guard == "lane":
                lane(env, "ASK-1", "2026-11-09T06:00:00Z")
            else:
                (Path(td) / "ps.txt").write_text("bash converge.sh --issue ASK-1 --max-rounds 4\n")
            edit_ticket(env, "ASK-1", title=built)
            led(env, "record-capout", "ASK-1", "hit the 3-round cap on PR #10")
            out = ladder(env, "--issue", "ASK-1", "--apply", script=script)
            check(f"step0: --issue under a {guard} hold labels nothing and closes no PR",
                  not log(env, "sync") and not destroyed(env), (out[-300:], log(env, "sync")))
    with tempfile.TemporaryDirectory() as td:
        # PR #899 round 1, finding 1: with the REAL process table, --issue saw its
        # own argv ("--issue ASK-1") and held itself on every tick. The shell that
        # starts it carries the same text, so it stays in the case.
        # THE ID IS THIS RUN'S OWN (ASK-7854). The real table holds the neighbours too:
        # GitHub runs test files side by side, the ladder tests all start
        # `cap-ladder.py --issue ASK-1`, and main went red on 9359decc2 that way.
        # `beside` is such a neighbour.
        env, mine = make_world(Path(td)), f"ASK-9{os.getpid()}"
        env["CAP_LADDER_PS"] = "ps -Ao pid=,args="
        for name in ("linear.json", "gh-world.json"):
            f = Path(td) / name
            f.write_text(re.sub(r"\bask-1\b", lambda m: mine if m[0].isupper() else mine.lower(), f.read_text(), flags=re.I))
        edit_ticket(env, mine, title=built)
        led(env, "record-capout", mine, "hit the 3-round cap on PR #10")
        fake = Path(td) / "beside/cap-ladder.py"
        fake.parent.mkdir()
        fake.write_text("import time\ntime.sleep(60)\n")
        beside = subprocess.Popen([sys.executable, str(fake), "--issue", "ASK-1", "--apply"])
        try:
            p = subprocess.run(["/bin/sh", "-c", f"{sys.executable} {script} --issue {mine} --apply; exit $?"],
                               env=env, capture_output=True, text=True, timeout=60)
        finally:
            beside.kill()
            beside.wait()
        out = p.stdout + p.stderr
        check("step0: --issue under the real ps is not held by its own command line",
              ["label", mine, label[2]] in log(env, "sync") and "a run is live" not in out, out[-300:])
    # PR #903 round 1, Codex P1 x2. The stand-in ps prints $PPID, the ladder's
    # own PID, so "mine" is decided by PID; 999999 is an identical second writer.
    for name, rows, held in (
            ("read-only step-0 checks and the drafter are not writers",
             ["python3 ticket_step0.py --issue ASK-1", "python3 linear-dor-drafter.py --issue ASK-1 --limit 1"], False),
            ("my own PID is not a second writer",
             ["$PPID python3 cap-ladder.py --issue ASK-1 --apply"], False),
            ("an identical writer under another PID holds",
             ["$PPID python3 cap-ladder.py --issue ASK-1 --apply",
              "999999 python3 cap-ladder.py --issue ASK-1 --apply"], True),
            ("a worker on the issue holds",
             ["999998 bash linear-worker.sh --apply --issue ASK-1"], True),
            # PR #903 round 4, minor 2: pr-owner.py's reviewer is a writer too.
            ("the reviewer pr-owner.py starts holds",
             ["999997 bash /x/kipi review 10 --repo o/r --issue ASK-1"], True)):
        with tempfile.TemporaryDirectory() as td:
            env = make_world(Path(td))
            fake = Path(td) / "pid_ps.sh"
            fake.write_text("#!/bin/sh\n" + "".join(f'echo "{r}"\n' for r in rows))
            fake.chmod(0o755)
            env["CAP_LADDER_PS"] = str(fake)
            edit_ticket(env, "ASK-1", title=built)
            led(env, "record-capout", "ASK-1", "hit the 3-round cap on PR #10")
            out = ladder(env, "--issue", "ASK-1", "--apply", script=script)
            labelled = label in log(env, "sync")
            check(f"step0 live(): {name}",
                  (("a run is live" in out and not labelled) if held else labelled), (out[-300:], log(env, "sync")))
    with tempfile.TemporaryDirectory() as td:
        # PR #899 round 1, finding 3: a lane that starts while step 0 runs wins.
        # The stand-in check writes the marker, then answers like the real one.
        env = make_world(Path(td))
        ground = Path(td) / "lane_then_ground.py"
        ground.write_text(
            "import json, os, subprocess, sys\n"
            f"d = {env['KIPI_LANES_DIR']!r}\nos.makedirs(d, exist_ok=True)\n"
            "open(os.path.join(d, 'ASK-1.json'), 'w').write(json.dumps({'issue': 'ASK-1', 'agent': 'sana-lane1',"
            " 'since': '2026-11-08T20:00:00Z', 'pr': '10', 'until': '2026-11-09T06:00:00Z'}))\n"
            f"sys.exit(subprocess.run([sys.executable, {str(STEP0_GROUND)!r}] + sys.argv[1:]).returncode)\n")
        env["KIPI_STEP0_GROUND"] = str(ground)
        edit_ticket(env, "ASK-1", title=built)
        led(env, "record-capout", "ASK-1", "hit the 3-round cap on PR #10")
        out = ladder(env, "--apply", script=script)
        check("step0: a lane that starts during the step-0 check holds the label",
              "STOP" in out and not log(env, "sync") and not destroyed(env), (out[-300:], log(env, "sync")))
    with tempfile.TemporaryDirectory() as td:
        # PR #893 round 3, minor 5: a step-0 release spends no RCA, so it takes no
        # --limit slot and a real cap still climbs the same night.
        env = make_world(Path(td))
        led(env, "record-capout", "ASK-1", "step 0: already built: q-system/.q-system/scripts/review-tier.py")
        led(env, "record-capout", "ASK-2", "hit the 3-round cap")
        out = ladder(env, "--apply", "--limit", "1", script=script)
        check("step0: a step-0 release takes no --limit slot: the real cap climbs in the same run",
              not ledger_row(env, "ASK-1").get("capout") and "over the limit" not in out
              and any(c[:2] == ["--kind", "rca"] for c in log(env, "fable")), out[-400:])
    with tempfile.TemporaryDirectory() as td:
        env = make_world(Path(td))
        (Path(td) / "broken.py").write_text("import sys\nsys.exit(1)\n")
        env["KIPI_STEP0_GROUND"] = str(Path(td) / "broken.py")
        edit_ticket(env, "ASK-1", title=built)
        led(env, "record-capout", "ASK-1", "hit the 3-round cap on PR #10")
        out = ladder(env, "--apply", script=script)
        check("step0: a broken check stops nothing: rung 1 runs, and the log says NOT CHECKED",
              any(c[:2] == ["--kind", "rca"] for c in log(env, "fable")) and "NOT CHECKED" in out
              and label not in log(env, "sync"), out[-400:])
    with tempfile.TemporaryDirectory() as td:
        # PR #903 round 5, major 1: the label's consumer. The nightly sweep drops
        # it from a ticket step 0 no longer stops, keeps it (and re-records the
        # flag) on one it still stops, and a dry run writes nothing. No cap needed.
        env = make_world(Path(td))
        fx = Path(env["CAP_LADDER_LINEAR_FIXTURE"])
        d = json.loads(fx.read_text())
        d["ASK-60"] = {"state_type": "backlog", "labels": ["owner:sana", "step0:already-built"],
                       "project": "kipi-system", "title": "Add a self-review pass to review-tier.py",
                       "description": "d"}
        d["ASK-61"] = {"state_type": "backlog", "labels": ["owner:sana", "step0:already-built"],
                       "project": "kipi-system", "title": built, "description": "d"}
        fx.write_text(json.dumps(d))
        out = ladder(env, script=script)
        check("step0 sweep: a dry run names the label it would remove and writes nothing",
              "would remove step0:already-built" in out and not log(env, "sync"), out[-400:])
        out = ladder(env, "--apply", script=script)
        unblocks = [c for c in log(env, "sync") if c[0] == "unblock"]
        check("step0 sweep: a ticket step 0 no longer stops loses the label; one it still stops keeps it",
              unblocks == [["unblock", "ASK-60", "step0:already-built"]]
              and ledger_row(env, "ASK-61").get("step0_labelled"), (out[-400:], log(env, "sync")))


def _cap_effect_receipts(tmp: Path, exhausted: bool) -> Path:
    world_dir = tmp / ("exhausted-world" if exhausted else "healthy-world")
    world_dir.mkdir()
    env = make_world(world_dir)
    env["KIPI_JOB_EFFECT_DIR"] = str(tmp / ("exhausted-effects" if exhausted else "healthy-effects"))
    if exhausted:
        fx = Path(env["CAP_LADDER_LINEAR_FIXTURE"])
        rows = json.loads(fx.read_text())
        rows.pop("ASK-1")
        fx.write_text(json.dumps(rows))
        st = Path(env["CAP_LADDER_STATE"])
        st.parent.mkdir(parents=True, exist_ok=True)
        st.write_text(json.dumps({"ASK-1": {"states": {
            f"o/r#10@{'a' * 40}:facts_unreadable": 3}}}))
        led(env, "record-capout", "ASK-1", "capped")
    for _ in range(2):
        ladder(env, "--apply")
    return Path(env["KIPI_JOB_EFFECT_DIR"])


def _fleet_health_output(tmp: Path, receipts: Path) -> tuple[int, str]:
    home = tmp / "health-home"
    home.mkdir(exist_ok=True)
    bin_dir = tmp / "health-bin"
    bin_dir.mkdir(exist_ok=True)
    for name in ("gh", "git", "launchctl", "osascript", "security"):
        p = bin_dir / name
        p.write_text("#!/bin/sh\nexit 1\n")
        p.chmod(0o755)
    (bin_dir / "crontab").write_text("#!/bin/sh\nexit 0\n")
    (bin_dir / "crontab").chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
           "KIPI_JOB_EFFECT_DIR": str(receipts), "KIPI_TEST": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C", "LC_ALL": "C"}
    proc = subprocess.run([sys.executable, str(SCRIPTS / "fleet-health-daily.py")],
                          env=env, cwd=tmp, capture_output=True, text=True, timeout=180)
    return proc.returncode, proc.stdout + proc.stderr


def case_fleet_health_receipts() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        receipts = _cap_effect_receipts(tmp, exhausted=True)
        rc, out = _fleet_health_output(tmp, receipts)
        red = [line for line in out.splitlines()
               if "RED" in line and "com.kipi.cap-ladder" in line]
        check("fleet health: two exhausted cap-ladder receipts print a RED line naming the job",
              rc == 0 and bool(red), (rc, out[-2000:]))
        healthy = _cap_effect_receipts(tmp, exhausted=False)
        rc, control = _fleet_health_output(tmp, healthy)
        bad = [line for line in control.splitlines()
               if "RED" in line and "com.kipi.cap-ladder" in line]
        check("fleet health: healthy control receipts print no RED line for cap-ladder",
              rc == 0 and not bad, (rc, control[-2000:]))


def main() -> int:
    with temporary_state_home():
        return _run_cases()


def _run_cases() -> int:
    t0 = time.monotonic()
    print("test_cap_ladder.py")
    cases = [case_worker, case_sites]
    if not LADDER.exists():
        check("cap-ladder.py exists", False, f"no {LADDER}: every cap still ends in a page and a park")
    else:
        cases = [case_rungs, case_decisions, case_merged_read_fault, case_events, case_edges,
                 case_owns, case_review_fixes, case_review_round2, case_ask_lifecycle,
                 case_pytest_refusal, case_review_687, case_mutant, case_lane_marker,
                 case_founder_asks_reach_chief, case_fleet_health_receipts] + cases
    # case_step0 runs from test_cap_ladder_step0.py, its own manifest entry: here it
    # was the longest case and pushed this file past its bound (PR #910 round 1).
    # list() re-raises any exception a case threw, so a crash still fails the file.
    def timed(case) -> float:
        start = time.monotonic()
        case()
        return time.monotonic() - start

    with ThreadPoolExecutor(max_workers=len(cases)) as pool:
        spent = list(pool.map(timed, cases))
    took = time.monotonic() - t0
    check(f"the cases overlap: {sum(spent):.0f}s of cases in {took:.0f}s, at least {MIN_OVERLAP:.0f} times",
          sum(spent) >= MIN_OVERLAP * took)
    print(f"\n{'FAIL' if FAILS else 'PASS'}: {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())

# RULE-2026-11-13-C (decisions.md): this file holds "nothing should be waiting for me" and
# "I dont use the q-morning - I use chief": founder asks go through one recorder and chief's gate.
