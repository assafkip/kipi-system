#!/usr/bin/env python3
"""Keep the road answering when its judge fails its own samples (ASK-3829).

    road-repair.py --samples
    road-repair.py --run-head SHA [--post NAME]
    road-repair.py --heads | --look [--since ISO]
    road-repair.py --measure DIR

A judge that passes road-files.json's samples answers normally. A broken one lets only a PR touching
listed road files go green, after a neutral kipi/road-repair marker; every other PR waits. WAITING is
completed + neutral for kipi/road-report, but a pending commit status for required kipi/road. Without --post, main's
required checks choose the name. --heads lists the open-PR heads for road.yml.
--look takes back a green kipi/road that main's judge did not write, and leaves kipi/road-fake on the commit.
--look also holds a kipi/reviewer-approved without a review. Not seen: whoever has the reviewer's login can post the
comment and the green, or the words of the light lane or of a carry.
The hosted reviewer (reviewer-hosted.yml) posts as a job too; it is off today, and once switched on this rule has to know it.
A good judge's WAITING also opens for runner files when GitHub measured a test red on main and green here.
--measure DIR compares HEAD^1 (main) with HEAD (GitHub's test merge). A test can be written to look at the change
instead of testing it: that is in plain sight of the reviewer, who stays required.
Exit 75: GitHub gave no answer three times, the judge ran out of time, or a head/listing failed.
Not seen: other wrong real-PR answers or faults in the judge or road.yml; break-glass-main-protection.sh is the exit.
"""
from __future__ import annotations
import argparse, functools, importlib.util, json, os, re, subprocess, sys, tempfile, time, urllib.parse
import xml.etree.ElementTree as ET; from pathlib import Path
HERE, ROOT = Path(__file__).resolve().parent, Path(__file__).resolve().parents[3]
JUDGE, LIST, PREFIX = HERE / "spec-merge-gate.py", HERE.parent / "road-files.json", "repos/{owner}/{repo}/"
PAUSE = 10
REVIEW = "kipi/reviewer-approved"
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
        env = os.environ
        run = ["-f", "target_url={GITHUB_SERVER_URL}/{GITHUB_REPOSITORY}/actions/runs/{GITHUB_RUN_ID}".format_map(env)
               ] if "GITHUB_RUN_ID" in env else []
        gh(["api", PREFIX + "statuses/" + sha, "-f", f"state={'success' if conclusion == 'success' else 'pending'}",
            "-f", "context=kipi/road", *run, "-f", f"description={title}"])
    else:
        answer = (["-f", "status=completed", "-f", f"conclusion={conclusion or 'neutral'}"]
                  if conclusion or name.endswith("-report") else ["-f", "status=in_progress"])
        gh(["api", PREFIX + "check-runs", "-f", f"name={name}", "-f", f"head_sha={sha}", *answer,
            "-f", f"output[title]={title}", "-f", f"output[summary]={title}"])
    if name != "kipi/road-repair" and os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"green={'true' if name == 'kipi/road' and conclusion == 'success' else 'false'}\n")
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

def fake(url, created, head, main, ask):
    """Why a green kipi/road is not the judge's. "" when it is, None while its run still goes on.
    A branch's own workflow posts as the same app, with any text and any url. GitHub alone writes a run's record, and
    main's road.yml alone names a job for the head and a step for the green. ask(path): GitHub's JSON, {} for a 404."""
    found = re.fullmatch(r"https://github\.com/[^/]+/[^/]+/actions/runs/([0-9]+)", url or "")
    if not found: return "it names no run"
    run = ask(f"actions/runs/{found[1]}")
    if run.get("path") != ".github/workflows/road.yml": return "its run is of another workflow"
    if run["event"] not in ("workflow_run", "workflow_dispatch") or run["head_branch"] != main:
        return "its run is not from main"
    # The button also starts on a tag that is called main, with the tag's file.
    if run["event"] == "workflow_dispatch" and ask(f"compare/refs/heads/{main}...{run['head_sha']}").get(
            "status") not in ("identical", "behind"): return "its run is not from main"
    listed = ask(f"actions/runs/{found[1]}/jobs?per_page=100")
    job = next((x for x in listed.get("jobs", []) if x["name"] == f"road {head}"), None)
    if job is None: return None if listed.get("total_count", 0) > 100 else "its run judged another head"
    if job["status"] != "completed": return None
    if not any(x["name"] == "kipi/road is green" and x["conclusion"] == "success" for x in job["steps"]):
        return "its run did not say green"
    # An old green of this head can be shown again after a later WAITING, so the time has to fit too.
    return "" if job["started_at"] <= created <= job["completed_at"] else "outside its run's time, as after a re-run"

def statuses(head, ask):
    """Every status of this commit, newest first, also those that a later status hides."""
    rows, page = [], 1
    while len(rows) == 100 * (page - 1):
        rows += ask(f"commits/{head}/statuses?per_page=100&page={page}")
        page += 1
    return rows

def greens(head, ask):
    """Every green kipi/road this commit ever had."""
    return [(x["target_url"], x["created_at"]) for x in statuses(head, ask) if x["context"] == "kipi/road" and x["state"] == "success"]

@functools.lru_cache
def reviewer():
    spec = importlib.util.spec_from_file_location("road_repair_reviewer", ROOT / "plugins/kipi-dsse/scripts/issue_runner.py")
    module = importlib.util.module_from_spec(spec); sys.modules[spec.name] = module
    spec.loader.exec_module(module); return module

def backed(n, head, rows, ask):
    """Why the newest of these statuses, a green kipi/reviewer-approved, has no review behind it. "" when it has one.
    The rule is the one by which an order imports an approval; only its questions go through `ask`."""
    # First, because a job can write the comment too, as the same bot.
    if (rows[0].get("creator") or {}).get("login") == "github-actions[bot]": return "a job posted it"
    module = reviewer()
    def get(_, path):
        path = path.removeprefix(PREFIX)
        if path.startswith(f"commits/{head}/statuses"): return rows
        try: found = ask(path)
        except RuntimeError as exc:
            if "HTTP 422" not in str(exc): raise
            found = {}
        # receipt-carry-approval.sh reads past the floor's red too: it can land on top of an approval.
        if "/statuses" in path:
            return [x for x in found if not (x["state"] == "failure" and (x.get("creator") or {}).get("login") == "github-actions[bot]")]
        # A PR can replace another at the same head (1863 replaced 1842). Each reader's comment is on the one it read.
        other = re.search(r"/issues/([0-9]+)$", str(found.get("issue_url", ""))) if "issues/comments/" in path else None
        if other and other[1] != str(n) and (ask(f"pulls/{other[1]}").get("head") or {}).get("sha") == head:
            found = {**found, "issue_url": f"/issues/{n}"}
        return found
    module._gh_json = get
    try: found = module._approval("{owner}/{repo}", str(n), head)
    except ValueError as exc: return "" if "A light lane status" in str(exc) else str(exc)
    date = ask(f"commits/{found['status']['url'].rsplit('/', 1)[-1]}")["commit"]["committer"]["date"]
    return "its review is older than the commit" if any(c and c.get("created_at", "") < date for c in (found["comment"], found.get("second_comment"))) else ""

def unread(n, head, merged, ask):
    """Why no review stands behind this head's green, or behind the green that a merge saw. "" when one does."""
    rows = [x for x in statuses(head, ask) if not merged or x["created_at"] <= merged]   # Later ones opened nothing.
    why = ""
    for i, row in enumerate(rows):
        if row.get("context") != REVIEW: continue
        if row.get("state") != "success": return why
        if not (reason := backed(n, head, rows[i:], ask)): return ""   # A repost can omit its link.
        why = why or reason
    return why

def thrice(call, what):
    for left in (2, 1, 0):
        try: return call()
        except Exception as exc: print(f"::warning::road-repair: {what}: {exc}", file=sys.stderr)
        time.sleep(PAUSE if left else 0)

LOOK = """query($owner:String!,$repo:String!){repository(owner:$owner,name:$repo){defaultBranchRef{name}
open:pullRequests(states:OPEN,first:100,orderBy:{field:UPDATED_AT,direction:DESC}){...p}
merged:pullRequests(states:MERGED,first:50,orderBy:{field:UPDATED_AT,direction:DESC}){...p}}}
fragment p on PullRequestConnection{nodes{number headRefOid baseRefName mergedAt commits(last:1){nodes{commit{
status{context(name:"kipi/road"){state targetUrl createdAt} known:context(name:"kipi/road-fake"){state} review:context(name:"kipi/reviewer-approved"){state createdAt creator{login}}}
statusCheckRollup{contexts(first:100){totalCount nodes{... on StatusContext{context state}
... on CheckRun{name conclusion databaseId detailsUrl checkSuite{workflowRun{file{path}}}}}}}}}}}}"""
OWN = {"verify": ".github/workflows/verify.yml", "validate": ".github/workflows/validate.yml", REVIEW: "the reviewer, who posts a status"}

def foreign(checks):
    """The required tests whose green was not made by a job of their own file. A pending status of the name holds it.
    GitHub knows the file of a run. It puts a check run made through the API under any run of the commit, but only a
    real job links to its own id. Not found: a pull request that changes the file itself."""
    held = {x.get("context") for x in checks if x.get("state") == "PENDING"}
    found = []
    for x in checks:
        name = x.get("name") or x.get("context")
        if name not in OWN or name in held or x.get("context") == REVIEW: continue
        if not {"SUCCESS", "SKIPPED", "NEUTRAL"} & {x.get("conclusion"), x.get("state")}: continue   # GitHub lets all three through
        run = (x.get("checkSuite") or {}).get("workflowRun") or {}
        own = (run.get("file") or {}).get("path") == OWN[name] and x["detailsUrl"].endswith(f"/job/{x['databaseId']}")
        if not own and name not in found: found.append(name)
    return found

def written(rows, what):
    """Stops at the first one that fails. The record comes first: a held green is not looked at again (PR #1897)."""
    return all(thrice(lambda: gh(args) or "done", what) is not None for args in rows)

def look(since):
    """Take back every green that is not the judge's, and leave a record on the commit, also after a merge.
    Too late when auto merge is on: GitHub merged 3 seconds after a fake (2026-12-29). This finds, it does not prevent."""
    def api(path):
        try: return json.loads(gh(["api", PREFIX + path]))
        except RuntimeError as exc:
            if "HTTP 404" in str(exc): return {}
            raise
    repo = thrice(lambda: json.loads(gh(["api", "graphql", "-F", "owner={owner}", "-F", "repo={repo}", "-f",
                                         "query=" + LOOK]))["data"]["repository"], "the greens could not be read")
    if repo is None: return 75
    main, missed = repo["defaultBranchRef"]["name"], 0
    # A merged one costs some calls in every look by the clock, and the token has 1000 an hour. So 6 hours, not a day.
    lately = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 6 * 3600))
    recent = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 2 * 3600))
    for pr in repo["open"]["nodes"] + repo["merged"]["nodes"]:
        n, head, merged, commit = pr["number"], pr["headRefOid"], pr["mergedAt"], pr["commits"]["nodes"][0]["commit"]
        status = commit["status"] or {}
        road = status.get("context")
        # The judge makes no check run of this name. Any job called so does, and GitHub counts it. Over 100 can hide it.
        checks = (commit["statusCheckRollup"] or {}).get("contexts") or {"totalCount": 0, "nodes": []}
        if not road and (checks["totalCount"] > 100 or any(x.get("name") == "kipi/road" for x in checks["nodes"])):
            road = {"state": "SUCCESS", "targetUrl": "", "createdAt": since}
        if pr["baseRefName"] != main: continue
        to = ["api", f"{PREFIX}statuses/{head}", "-f"]
        # Nothing to ask here, so no --since: the look by the clock and every other one sees the same.
        for name in [] if merged and (status.get("known") or merged < lately) else foreign(checks["nodes"]):
            print(f"road: FAKE GREEN on PR #{n} at {head[:8]}: {name} is not from {OWN[name]}")
            hold = [*to, f"context={name}", "-f", "state=pending", "-f",
                    f"description=this green is not from {OWN[name]}. Find who made it. A new push clears this"]
            mark = [*to, "context=kipi/road-fake", "-f", "state=success", "-f", f"description={name} is not from {OWN[name]}"]
            missed += not written([mark] if merged else [mark, hold], f"PR #{n}")
        # A login's green starts no workflow, so only the clock asks for it, for 2 hours: 5 questions each time.
        review = status.get("review")
        if review and not (merged and status.get("known")) and (merged or review["state"] == "SUCCESS") \
                and (not since or (review.get("creator") or {}).get("login") == "github-actions") \
                and max(review["createdAt"], merged or "") >= (since or recent):
            answer = thrice(lambda: [unread(n, head, merged, api)], f"PR #{n}"); missed += answer is None
            if (why := answer and answer[0]):
                print(f"road: FAKE GREEN on PR #{n} at {head[:8]}: {REVIEW}: {why}")
                said = f"{REVIEW} is not from a review: {why}"
                mark = [*to, "context=kipi/road-fake", "-f", "state=success", "-f", f"description={said[:140]}"]
                said = f"no review stands behind this green: {why[:50]}. Way out: pr-review-agent.sh {n} --post --full"
                hold = [*to, f"context={REVIEW}", "-f", "state=pending", "-f", f"description={said}"]
                missed += not written([mark] if merged else [mark, hold], f"PR #{n}")
        if not road: continue
        if max(road["createdAt"], merged or "") < (since or (lately if merged else "")): continue
        if status.get("known") if merged else road["state"] != "SUCCESS": continue
        # After a merge a fake can hide behind a later pending, and an honest pending is no fake (PR #1888 r1).
        def reason():
            rows = greens(head, api) if merged and status.get("context") else [(road["targetUrl"], road["createdAt"])]
            return [next((why for row in rows if (why := fake(*row, head, main, api))), "")]
        answer = thrice(reason, f"PR #{n}")
        missed += answer is None
        why = answer and answer[0]
        if not why: continue   # the judge's own, still running, or no answer: nothing is written
        print(f"road: FAKE GREEN on PR #{n} at {head[:8]}: {why}")
        said = f"road: this green was not the judge's: {why}. Find who posted it, then run road.yml with ask-open"
        # The record is a success, because readers take any other word for a failed test.
        writes = [[*to, "context=kipi/road-fake", "-f", "state=success", "-f", f"description={why}"]]
        if not merged: writes.append([*to, "context=kipi/road", "-f", "state=pending", "-f", f"description={said[:140]}"])
        missed += not written(writes, f"PR #{n}")
    return 75 if missed else 0

def heads():
    rows = thrice(open_prs, "the open pull requests could not be read")
    found = list(dict.fromkeys(head for _, head, base, default in rows or [] if base == default))
    if found: print(json.dumps(found))
    return 75 if rows is None else 0

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    way = ap.add_mutually_exclusive_group(required=True)
    way.add_argument("--samples", action="store_true")
    way.add_argument("--run-head", metavar="SHA")
    way.add_argument("--heads", action="store_true")
    way.add_argument("--look", action="store_true")
    way.add_argument("--measure", metavar="DIR")
    ap.add_argument("--post", metavar="NAME")
    ap.add_argument("--since", metavar="ISO", default="")
    a = ap.parse_args(argv)
    if a.samples: return samples()
    if a.measure is not None: return measure(a.measure)
    if a.heads: return heads()
    if a.look: return look(a.since)
    return run_head(a.run_head, a.post if a.post is not None else asked_name())
if __name__ == "__main__":
    sys.exit(main())
