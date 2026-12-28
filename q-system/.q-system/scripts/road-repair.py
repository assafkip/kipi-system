#!/usr/bin/env python3
"""Keep the road answering when its judge fails its own samples (ASK-3829).

    road-repair.py --samples
    road-repair.py --run-head SHA --post NAME

A judge that passes road-files.json's samples answers normally. A broken one lets only a PR touching
listed road files go green, after a neutral kipi/road-repair marker; every other PR waits neutral.
Exit 75: GitHub gave no answer three times, or the judge ran out of time; nothing went green then.
Not seen: a judge that is right on the samples and wrong on a real PR, or a fault in itself or road.yml;
break-glass-main-protection.sh is the exit for those. Reviewer and tests stay required.
"""
from __future__ import annotations
import argparse, importlib.util, json, re, subprocess, sys, time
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
def post(n, sha, name, conclusion, title):
    title = title[:120]
    gh(["api", PREFIX + "check-runs", "-f", f"name={name}", "-f", f"head_sha={sha}",
        "-f", "status=completed", "-f", f"conclusion={conclusion}", "-f", f"output[title]={title}",
        "-f", f"output[summary]={title}"])
    print(title)

def samples():
    data = json.loads(LIST.read_text())
    spec = importlib.util.spec_from_file_location("spec_merge_gate_samples", JUDGE)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        print(f"samples: the judge did not load: {exc}")
        return 1
    wrong = 0
    for sample in data["samples"]:
        answers = {**data["answers"], **sample["but"]}
        def answer(args, cwd, until=None):
            key = "pr" if args[:2] == ["pr", "view"] else args[-1].removeprefix(PREFIX)
            if key not in answers: raise RuntimeError(f"no sample answer for {key}")
            value = answers[key]
            return value if isinstance(value, str) else json.dumps(value)
        module.gh = answer
        try:
            got = module.road("1", str(ROOT))[0]
            if got != sample["want"]:
                print(f"samples: {sample['name']}: got {got!r}, want {sample['want']!r}")
                wrong += 1
        except Exception as exc:
            print(f"samples: {sample['name']}: {type(exc).__name__}: {exc}")
            wrong += 1
    if data["samples"] and not wrong: print("samples: all right")
    return int(bool(wrong))

def repair(sha, name, said):
    print(*said.splitlines()[-5:], sep="\n")
    listed = gh(["api", "--paginate", PREFIX + "pulls?state=open&per_page=100", "--jq",
                 ".[] | [.number, .head.sha, .base.ref, .base.repo.default_branch] | @tsv"])
    found = [row.split("\t") for row in listed.splitlines()]
    found = [(n, default) for n, head, base, default in found if head == sha and base == default]
    if not found: print(f"road: commit {sha} is no open pull request's head into its default branch; nothing was written")
    allowed = set(json.loads(LIST.read_text())["files"])
    compares = {d: json.loads(gh(["api", f"{PREFIX}compare/{d}...{sha}"]))["files"] for _, d in found}
    for n, default in found:
        rows = compares[default]
        names = [x for row in rows for x in (row["filename"], row.get("previous_filename")) if x is not None]
        if len(names) != sum(1 + ("previous_filename" in row) for row in rows): raise RuntimeError("bad file name")
        outside = next((x for x in names if x not in allowed), None)
        if rows and len(rows) < 300 and outside is None:
            title = f"road: REPAIR PR #{n}: the judge is broken and only road files are touched"
            post(n, sha, "kipi/road-repair", "neutral", title)  # pr-owner.py must list this before green.
            post(n, sha, name, "success", title)
        else:
            reason = ("no files in the comparison" if not rows else "the file list may be cut at 300"
                      if len(rows) >= 300 else f"outside road files: {outside}")
            post(n, sha, name, "neutral", f"road: WAITING PR #{n}: REPAIR mode: {reason}")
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
        # The job ends after 5 minutes, and a job that is cut off reads as red CI.
        return run([sys.executable, str(JUDGE), "--run-head", sha, "--road", "--post", name], 200, False).returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"::warning::road-repair: the good judge could not finish: {exc}")
    return 75

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--samples", action="store_true")
    ap.add_argument("--run-head", metavar="SHA")
    ap.add_argument("--post", metavar="NAME")
    a = ap.parse_args(argv)
    if a.samples and not a.post and a.run_head is None: return samples()
    if a.run_head is not None and a.post and not a.samples: return run_head(a.run_head, a.post)
    ap.error("usage: --samples, or --run-head SHA --post NAME")
if __name__ == "__main__":
    sys.exit(main())
