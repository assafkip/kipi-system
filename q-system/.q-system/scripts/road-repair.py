#!/usr/bin/env python3
"""Keep the road answering when its judge fails its own samples (ASK-3829).

    road-repair.py --samples
    road-repair.py --run-head SHA [--post NAME]
    road-repair.py --open [--post NAME]

A judge that passes road-files.json's samples answers normally. A broken one lets only a PR touching
listed road files go green, after a neutral kipi/road-repair marker; every other PR waits. WAITING is
completed + neutral for kipi/road-report, but a pending commit status for required kipi/road. Without --post, main's
required checks choose the name. --open asks distinct open-PR heads into the default branch, four at once.
Exit 75: GitHub gave no answer three times, the judge ran out of time, or an --open head/listing failed.
Not seen: a judge that is right on the samples and wrong on a real PR, or a fault in itself or road.yml;
break-glass-main-protection.sh is the exit for those. Reviewer and tests stay required.
"""
from __future__ import annotations
import argparse, concurrent.futures, importlib.util, json, re, subprocess, sys, time
from pathlib import Path
HERE, ROOT = Path(__file__).resolve().parent, Path(__file__).resolve().parents[3]
JUDGE, LIST, PREFIX = HERE / "spec-merge-gate.py", HERE.parent / "road-files.json", "repos/{owner}/{repo}/"
PAUSE = 10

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

def version_only(row, names):
    """validate refuses a change under plugins/ without a new version, so a repair there brings its manifest too."""
    plugin = re.fullmatch(r"(plugins/[^/]+/)\.claude-plugin/plugin\.json", row["filename"])
    changed = "\n".join(x for x in (row.get("patch") or "").split("\n") if x[:1] in ("+", "-"))
    return bool(plugin and "previous_filename" not in row and any(x.startswith(plugin[1]) for x in names)
                and re.fullmatch(r'-\s*"version": "[\d.]+",?\n\+\s*"version": "[\d.]+",?', changed))

def repair(sha, name, said):
    print(*said.splitlines()[-5:], sep="\n")
    found = [(n, default) for n, head, base, default in open_prs() if head == sha and base == default]
    if not found: print(f"road: commit {sha} is no open pull request's head into its default branch; nothing was written")
    allowed = set(json.loads(LIST.read_text())["files"])
    for n, default in found:
        rows = json.loads(gh(["api", f"{PREFIX}compare/{default}...{sha}"]))["files"]
        names = [[row["filename"], row.get("previous_filename", row["filename"])] for row in rows]
        listed = {x for pair in names for x in pair} & allowed
        outside = next((x for row, pair in zip(rows, names) for x in pair
                        if x not in allowed and not version_only(row, listed)), None)
        if rows and len(rows) < 300 and outside is None:
            title = f"road: REPAIR PR #{n}: the judge is broken and only road files are touched"
            post(n, sha, "kipi/road-repair", "neutral", title)  # pr-owner.py must list this before green.
            post(n, sha, name, "success", title)
        else:
            reason = ("no files in the comparison" if not rows else "the file list may be cut at 300"
                      if len(rows) >= 300 else f"outside road files: {outside}")
            post(n, sha, name, None, f"road: WAITING PR #{n}: REPAIR mode: {reason}")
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
        return run([sys.executable, str(JUDGE), "--run-head", sha, "--road", "--post", name], 200, False).returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"::warning::road-repair: the good judge could not finish: {exc}")
    return 75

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
    ap.add_argument("--post", metavar="NAME")
    a = ap.parse_args(argv)
    if a.samples: return samples()
    name = a.post if a.post is not None else asked_name()
    return ask_open(name) if a.open else run_head(a.run_head, name)
if __name__ == "__main__":
    sys.exit(main())
