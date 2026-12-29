#!/usr/bin/env python3
"""Keep the road answering when its judge fails its own samples (ASK-3829).

    road-repair.py --samples
    road-repair.py --run-head SHA [--post NAME]
    road-repair.py --open [--post NAME]
    road-repair.py --measure DIR

A judge that passes road-files.json's samples answers normally. A broken one lets only a PR touching
listed road files go green, after a neutral kipi/road-repair marker; every other PR waits. WAITING is
completed + neutral for kipi/road-report, but a pending commit status for required kipi/road. Without --post, main's
required checks choose the name. --open asks distinct open-PR heads into the default branch, four at once.
A good judge's WAITING also opens for runner files when GitHub measured a test red on main and green here.
--measure DIR compares HEAD^1 (main) with HEAD (GitHub's test merge). A test can be written to look at the change
instead of testing it: that is in plain sight of the reviewer, who stays required.
Exit 75: GitHub gave no answer three times, the judge ran out of time, or an --open head/listing failed.
Not seen: other wrong real-PR answers or faults in the judge or road.yml; break-glass-main-protection.sh is the exit.
"""
from __future__ import annotations
import argparse, concurrent.futures, importlib.util, json, os, re, subprocess, sys, tempfile, time, urllib.parse
import xml.etree.ElementTree as ET; from pathlib import Path
HERE, ROOT = Path(__file__).resolve().parent, Path(__file__).resolve().parents[3]
JUDGE, LIST, PREFIX = HERE / "spec-merge-gate.py", HERE.parent / "road-files.json", "repos/{owner}/{repo}/"
PAUSE = 10
WAY_JOB, WAY_STEP, FLOW = "road way-in", "a test is red on main and green here", ".github/workflows/verify.yml"

def run(args, seconds, capture):
    return subprocess.run(args, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=capture,
                          text=True, errors="replace", timeout=seconds)
def gh(args):
    p = run(["gh", *args], 15, True)   # three rounds of these fit in the job's 5 minutes
    if p.returncode: raise RuntimeError(" ".join((p.stderr or p.stdout).split())[:200] or f"gh exited {p.returncode}")
    return p.stdout
def asked_name():
    """kipi/road once main requires it, else the report. So no head carries an old neutral kipi/road when the
    switch comes, and GitHub holds every pull request until the judge has answered it under that name."""
    try:
        default = gh(["api", "repos/{owner}/{repo}", "--jq", ".default_branch"]).strip()
        if not default or default == "null": raise KeyError("default_branch")
        data = json.loads(gh(["api", PREFIX + "branches/" + default]))
        names = [check["context"] for check in data["protection"]["required_status_checks"]["checks"]]
        return "kipi/road" if "kipi/road" in names else "kipi/road-report"
    except Exception as exc:
        print(f"::warning::road-repair: main's required checks could not be read, so the answer goes to kipi/road, which holds: {exc!r}")
        return "kipi/road"
def post(n, sha, name, conclusion, title):
    title = title[:120]
    if name == "kipi/road":   # why a status: see report() in spec-merge-gate.py
        gh(["api", PREFIX + "statuses/" + sha, "-f", f"state={'success' if conclusion == 'success' else 'pending'}",
            "-f", "context=kipi/road", "-f", f"description={title}"])
    else:
        answer = (["-f", "status=completed", "-f", f"conclusion={conclusion or 'neutral'}"]
                  if conclusion or name.endswith("-report") else ["-f", "status=in_progress"])
        gh(["api", PREFIX + "check-runs", "-f", f"name={name}", "-f", f"head_sha={sha}", *answer,
            "-f", f"output[title]={title}", "-f", f"output[summary]={title}"])
    print(title)

def open_prs():
    return [row.split("\t") for row in gh(["api", "--paginate", PREFIX + "pulls?state=open&per_page=100", "--jq",
        ".[] | [.number, .head.sha, .base.ref, .base.repo.default_branch] | @tsv"]).splitlines()]

def samples():
    data, wrong = json.loads(LIST.read_text()), 0
    spec = importlib.util.spec_from_file_location("spec_merge_gate_samples", JUDGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)   # what it raises ends this process, and run_head() reads that as broken
    for sample in data["samples"]:
        answers = {**data["answers"], **sample["but"]}
        def answer(args, cwd, until=None):
            key = "pr" if args[:2] == ["pr", "view"] else args[-1].removeprefix(PREFIX)
            if key not in answers: raise RuntimeError(f"no sample answer for {key}")
            value = answers[key]
            return value if isinstance(value, str) else json.dumps(value)
        module.gh = answer
        got = module.road("1", str(ROOT))[0]
        if got != sample["want"]:
            print(f"samples: {sample['name']}: got {got!r}, want {sample['want']!r}")
            wrong += 1
    if data["samples"] and not wrong: print("samples: all right")
    return int(bool(wrong))

def test_name(path): return Path(path).name.startswith("test_") and path.endswith(".py")

def version_only(row, names):
    """validate refuses a change under plugins/ without a new version, so a repair there brings its manifest too."""
    plugin = re.fullmatch(r"(plugins/[^/]+/)\.claude-plugin/plugin\.json", row["filename"])
    changed = "\n".join(x for x in (row.get("patch") or "").split("\n") if x[:1] in ("+", "-"))
    return bool(plugin and "previous_filename" not in row and any(x.startswith(plugin[1]) for x in names)
                and re.fullmatch(r'-\s*"version": "[\d.]+",?\n\+\s*"version": "[\d.]+",?', changed))

def file_list(default, sha, allowed):
    rows = json.loads(gh(["api", f"{PREFIX}compare/{default}...{sha}"]))["files"]
    names = [[row["filename"], row.get("previous_filename", row["filename"])] for row in rows]
    listed = {x for pair in names for x in pair} & allowed
    outside = next((x for row, pair in zip(rows, names) for x in pair
                    if x not in allowed and not version_only(row, listed)), None)
    return rows, names, ("no files in the comparison" if not rows else "the file list may be cut at 300"
                         if len(rows) >= 300 else f"outside road files: {outside}" if outside is not None else None)

def repair(sha, name, said):
    print(*said.splitlines()[-5:], sep="\n")
    found = [(n, default) for n, head, base, default in open_prs() if head == sha and base == default]
    if not found: print(f"road: commit {sha} is no open pull request's head into its default branch; nothing was written")
    allowed = set(json.loads(LIST.read_text())["files"])
    for n, default in found:
        _, _, reason = file_list(default, sha, allowed)
        if reason is None:
            title = f"road: REPAIR PR #{n}: the judge is broken and only road files are touched"
            post(n, sha, "kipi/road-repair", "neutral", title)  # pr-owner.py must list this before green.
            post(n, sha, name, "success", title)
        else: post(n, sha, name, None, f"road: WAITING PR #{n}: REPAIR mode: {reason}")

def way_in(n, sha, default, name):
    def api(path): return json.loads(gh(["api", path]))
    data = json.loads(LIST.read_text()); allowed = set(data["files"]) | set(data["runner"])
    rows, names, reason = file_list(default, sha, allowed)
    if any(x.startswith(".github/") for pair in names for x in pair): return "changes a workflow"
    if reason: return reason
    if not any(row["filename"] in allowed and test_name(row["filename"]) for row in rows): return "no test"
    pull = api(f"{PREFIX}pulls/{n}"); head = pull["head"]
    if not head.get("repo") or head["repo"]["id"] != pull["base"]["repo"]["id"]: return "a fork"
    events = gh(["api", "--paginate", f"{PREFIX}issues/{n}/events?per_page=100", "--jq", ".[].event"])
    if any("base_ref" in x or "base_change" in x for x in events.splitlines()): return "its base was changed"
    # A pull_request run uses its merge's base workflow. A side base can give the same head, branch and path,
    # and GitHub's record omits the base. So this branch must have had only this PR, and never another base.
    pulls = api(f"{PREFIX}pulls?state=all&per_page=100&head={urllib.parse.quote(head['label'], safe='')}")
    if [x["number"] for x in pulls] != [int(n)]: return "another pull request had this branch"
    runs = api(f"{PREFIX}actions/workflows/verify.yml/runs?event=pull_request&per_page=100&head_sha={sha}")
    latest = max(runs["workflow_runs"], key=lambda x: x["id"], default={})
    if not (latest.get("path") == FLOW and latest.get("event") == "pull_request" and latest.get("head_sha") == sha
            and latest.get("head_branch") == head["ref"] and latest.get("status") == "completed"
            and (latest.get("head_repository") or {}).get("id") == head["repo"]["id"]): return "no finished run"
    # A login or token can write a status or check run. GitHub alone writes a run's record and its step results.
    found = [x for x in api(f"{PREFIX}actions/runs/{latest['id']}/jobs?per_page=100")["jobs"] if x.get("name") == WAY_JOB]
    if len(found) != 1 or not any(x.get("name") == WAY_STEP and x.get("conclusion") == "success"
                                  for x in found[0].get("steps", [])): return "not measured"
    title = f"road: REPAIR PR #{n} WITHOUT A CLOSED ORDER: road files only; red on main, green here; close order after"
    post(n, sha, "kipi/road-repair", "neutral", title)  # The record must exist before the green.
    post(n, sha, name, "success", title)

def run_head(sha, name):
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        print("::warning::road-repair: --run-head must be 40 lowercase hexadecimal characters; GitHub was not asked")
        return 0
    try:
        p = run([sys.executable, str(Path(__file__).resolve()), "--samples"], 60, True)
        said, good = p.stdout + p.stderr, p.returncode == 0 and p.stdout.splitlines()[-1:] == ["samples: all right"]
    except (OSError, subprocess.TimeoutExpired) as exc:
        said, good = f"samples: could not finish: {exc}", False
    if not good:
        for left in (2, 1, 0):
            try:
                repair(sha, name, said)
                return 0
            except Exception as exc:
                print(f"::warning::road-repair: REPAIR mode could not answer; nothing went green: {exc}")
            time.sleep(PAUSE if left else 0)
        return 75
    try:
        # The workflow_run job ends after 5 minutes, and a job that is cut off reads as red CI.
        p = run([sys.executable, str(JUDGE), "--run-head", sha, "--road", "--post", name], 200, True)
        sys.stdout.write(p.stdout); sys.stderr.write(p.stderr)
        if p.returncode: return p.returncode
        lines = (p.stdout + p.stderr).splitlines()
        if not any(x.startswith("road: WAITING PR #") for x in lines): return 0
        for left in (2, 1, 0):
            try:
                found = [(n, default) for n, head, base, default in open_prs() if head == sha and base == default
                         and any(x.startswith(f"road: WAITING PR #{n} at {sha[:8]}") for x in lines)]
                for n, default in found:
                    reason = way_in(n, sha, default, name); reason and print(f"road: no way in for PR #{n}: {reason}")
                return 0
            except Exception as exc: print(f"::warning::road-repair: way in failed: {exc}"); time.sleep(left and PAUSE)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"::warning::road-repair: the good judge could not finish: {exc}")
    return 75

def measure(directory):
    try:
        def git(*args, at=directory):
            p = run(["git", "-C", at, *args], 30, True)
            if p.returncode: raise RuntimeError(" ".join((p.stderr or p.stdout).split())[:200])
            return p.stdout
        names = git("diff", "--name-only", "--no-renames", "HEAD^1", "HEAD").splitlines()
        data = json.loads(LIST.read_text()); allowed = set(data["files"]) | set(data["runner"])
        if any(x.startswith(".github/") for x in names): raise RuntimeError("changes a workflow")
        outside = next((x for x in names if x not in allowed
                        and not re.fullmatch(r"plugins/[^/]+/\.claude-plugin/plugin\.json", x)), None)
        if outside is not None: raise RuntimeError(f"outside road files: {outside}")
        merge = git("rev-parse", "HEAD").strip(); env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        tests = [x for x in names if test_name(x)
                 and run(["git", "-C", directory, "cat-file", "-e", f"{merge}:{x}"], 30, True).returncode == 0]
        if not tests: raise RuntimeError("no test")
        with tempfile.TemporaryDirectory(prefix="road-measure-") as tmp:
            tree, answers = Path(tmp) / "tree", []; git("worktree", "add", "--detach", str(tree), "HEAD^1")
            try:
                for source in (tests, ["."]):
                    git("restore", "--source", merge, "--staged", "--worktree", "--", *source, at=tree)
                    report = str(Path(tmp) / f"{len(answers)}.xml")
                    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--junitxml",
                                        report, *tests], cwd=tree, env=env, stdin=subprocess.DEVNULL,
                                       capture_output=True, text=True, errors="replace", timeout=480)
                    print(f"{'on main' if not answers else 'here'}:", *p.stdout.splitlines()[-5:], sep="\n")
                    answers.append({f"{x.get('classname')}::{x.get('name')}": {c.tag for c in x}
                                    for x in ET.parse(report).getroot().iter("testcase")})
                proven = sorted(k for k, tags in answers[1].items() if not tags & {"failure", "error", "skipped"}
                                and "failure" in answers[0].get(k, ())); good = p.returncode == 0 and bool(proven)
            finally: git("worktree", "remove", "--force", str(tree))
        print(f"measured: {'yes' if good else 'no'}: {', '.join(proven[:3]) or 'none'}"); return int(not good)
    except Exception as exc: print(f"measured: no: {exc}"); return 1

def ask_open(name):
    for left in (2, 1, 0):
        try:
            rows = open_prs()
            break
        except Exception as exc:
            print(f"::warning::road-repair: the open pull requests could not be read: {exc}")
            time.sleep(PAUSE if left else 0)
    else:
        print("road: asked 0 heads; 0 got no answer")
        return 75
    heads = sorted({head for _, head, base, default in rows if base == default})
    def again(sha):
        try: return run_head(sha, name)
        except Exception: return 75
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        answers = list(pool.map(again, heads))
    missed = sum(answer != 0 for answer in answers)
    print(f"road: asked {len(heads)} heads; {missed} got no answer")
    return 75 if missed else 0

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    way = ap.add_mutually_exclusive_group(required=True)
    way.add_argument("--samples", action="store_true")
    way.add_argument("--run-head", metavar="SHA")
    way.add_argument("--open", action="store_true")
    way.add_argument("--measure", metavar="DIR")
    ap.add_argument("--post", metavar="NAME")
    a = ap.parse_args(argv)
    if a.samples: return samples()
    if a.measure is not None: return measure(a.measure)
    name = a.post if a.post is not None else asked_name()
    return ask_open(name) if a.open else run_head(a.run_head, name)
if __name__ == "__main__":
    sys.exit(main())
