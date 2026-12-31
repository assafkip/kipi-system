#!/usr/bin/env python3
"""Paired test for review-tier.py --risk (ASK-7787: approval by risk).

Runs the REAL script by subprocess. Every input (path lists, verdict records,
receipts) is written into a throwaway tempdir; no case reads a live data path.

  high      a launchd plist is HIGH and refused (exit 11) with no second signal
  normal    a docs-only change is NORMAL (exit 0)
  seat      a second approval on the same head from a DIFFERENT seat allows it;
            the same seat, another sha, or a non-approval does not
  receipt   a live PASS receipt for the issue on this head allows it
  exempt    a capability fragment named after a secret test is not a credential change
  road      the files that decide a merge on kipi/road are HIGH, their neighbours are not
  errors    no paths fails closed (exit 2, never 0)
  mutation  remove the launchd class from a copy of the script: the plist case
            must flip to exit 0, or this test proves nothing
"""
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
TIER = HERE / "review-tier.py"
SHA = "0123456789abcdef0123456789abcdef01234567"
PLIST = ["automation/com.kipi.example-job.plist"]
DOCS = ["docs/notes.md", "README.md"]
ROAD = [".github/workflows/road.yml", ".github/workflows/verify.yml", "q-system/.q-system/road-files.json",
        *(f"q-system/.q-system/scripts/{x}.py" for x in ("spec-merge-gate", "road-repair", "order-close-delta", "skeleton_bytes")),
        *(f"plugins/kipi-dsse/scripts/{x}.py" for x in ("issue_runner", "prd_road"))]
FAILS = []


def run(tmp, paths, script=TIER, **kw):
    pf = tmp / "paths.txt"
    pf.write_text("\n".join(paths) + ("\n" if paths else ""))
    cmd = [sys.executable, str(script), "--risk", "--json", "--paths-file", str(pf), "--sha", SHA]
    for k, v in kw.items():
        cmd += [f"--{k.replace('_', '-')}", str(v)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    try:
        out = json.loads(r.stdout) if r.stdout.strip() else {}
    except ValueError:
        out = {}
    return r.returncode, out


def check(name, cond, detail=""):
    print(("  ok: " if cond else "FAIL: ") + name + ("" if cond else f" ({detail})"))
    if not cond:
        FAILS.append(name)


def record(tmp, name, **fields):
    p = tmp / name
    p.write_text(json.dumps(fields))
    return p


def main():
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)

        rc, out = run(tmp, PLIST)
        check("high: plist is HIGH, exit 11", rc == 11 and out.get("risk") == "high"
              and "launchd" in out.get("classes", {}), f"rc={rc} out={out}")

        rc, out = run(tmp, DOCS)
        check("normal: docs-only is NORMAL, exit 0", rc == 0 and out.get("risk") == "normal",
              f"rc={rc} out={out}")

        prim = record(tmp, "prim.json", head_sha=SHA, usable=True, verdict="APPROVE",
                      reviewed_by="codex:primary/gpt-5.6-sol")
        other = record(tmp, "other.json", head_sha=SHA, usable=True, verdict="APPROVE",
                       reviewed_by="claude:opus")
        rc, _ = run(tmp, PLIST, primary_record=prim, second_record=other)
        check("seat: a different seat approving this head allows it", rc == 0, f"rc={rc}")

        same = record(tmp, "same.json", head_sha=SHA, usable=True, verdict="APPROVE",
                      reviewed_by="codex:primary/gpt-5.6-sol")
        rc, _ = run(tmp, PLIST, primary_record=prim, second_record=same)
        check("seat: the same seat twice is one opinion", rc == 11, f"rc={rc}")

        stale = record(tmp, "stale.json", head_sha="f" * 40, usable=True, verdict="APPROVE",
                       reviewed_by="claude:opus")
        rc, _ = run(tmp, PLIST, primary_record=prim, second_record=stale)
        check("seat: an approval of another sha does not count", rc == 11, f"rc={rc}")

        block = record(tmp, "block.json", head_sha=SHA, usable=True, verdict="REQUEST CHANGES",
                       reviewed_by="claude:opus")
        rc, _ = run(tmp, PLIST, primary_record=prim, second_record=block)
        check("seat: a non-approval does not count", rc == 11, f"rc={rc}")

        rec = tmp / "receipts.jsonl"
        rec.write_text(json.dumps({"ticket": "ASK-1", "verdict": "PASS", "runtime": SHA[:8]}) + "\n")
        rc, _ = run(tmp, PLIST, receipts=rec, issue="ASK-1")
        check("receipt: live PASS on this head for this issue allows it", rc == 0, f"rc={rc}")
        rc, _ = run(tmp, PLIST, receipts=rec, issue="ASK-2")
        check("receipt: a PASS for another issue does not count", rc == 11, f"rc={rc}")

        frag = ["q-system/.q-system/capability/expected_tests/"
                "q-system__.q-system__scripts__test_secret_reach_inventory.py.json"]
        rc, out = run(tmp, frag)
        check("exempt: a capability fragment is not a credential change", rc == 0,
              f"rc={rc} out={out}")

        rc, _ = run(tmp, [])
        check("errors: no paths fails closed (exit 2)", rc == 2, f"rc={rc}")

        # What decides a merge on kipi/road (PR 1871 was graded normal and got one reader). Paths of this
        # repo; a project gets road.yml from the sync (PR 1968) and never the registry, so that one decides.
        root = HERE.parents[2]
        for path in ROAD:
            rc, out = run(tmp, [path])
            check(f"road: {path} is HIGH", rc == 11 and "road_judge" in json.dumps(out), f"rc={rc} {out}")
            check(f"road: {path} exists", (root / path).is_file() or not (root / "instance-registry.json").is_file())
        # A change of these can post another required green, or takes away the push guard that refuses one (PR 1895).
        for path in ("lefthook.yml", "q-system/.q-system/scripts/prepush-workflow-guard.py",
                     *(f".github/workflows/{x}.yml" for x in ("validate", "reviewer-floor", "reviewer-hosted"))):
            rc, out = run(tmp, [path])
            check(f"green: {path} is HIGH", rc == 11 and "road_judge" in json.dumps(out), f"rc={rc} {out}")
        # The modules those load decide the answer too (review of PR 1874): the road's own list is the source.
        data = json.loads((HERE.parent / "road-files.json").read_text())
        listed = [x for x in (*data["files"], *data["runner"]) if not pathlib.Path(x).name.startswith(("test_", "test-"))]
        for path in listed:
            rc, out = run(tmp, [path])
            check(f"road: {path}, on the road's list, is HIGH", rc == 11 and "road_judge" in json.dumps(out), f"rc={rc} {out}")
        check("road: the list names what the first review missed", {"plugins/kipi-dsse/scripts/issue_findings.py",
              "plugins/kipi-dsse/scripts/concurrency.py", "plugins/prd-os/scripts/prd_split.py"} <= set(listed))
        alone = tmp / "copy/scripts/review-tier.py"
        alone.parent.mkdir(parents=True)
        shutil.copy(TIER, alone)
        shutil.copy(HERE / "review-outcome-watch.py", alone.parent)
        for text, want in (("{", 11), ('{"files": []}', 11), (None, 0)):   # broken: every change is HIGH; no list: the names above
            if text: (alone.parents[1] / "road-files.json").write_text(text)
            else: (alone.parents[1] / "road-files.json").unlink()
            check(f"road: a list of {text!r} makes an app change exit {want}", run(tmp, ["app/main.py"], script=alone)[0] == want)
        for path in (".github/workflows/gates.yml", "q-system/.q-system/scripts/road-replay.py",
                     "q-system/.q-system/tests/test_road_repair.py", "app/verify.yml"):
            rc, out = run(tmp, [path])
            check(f"road: the neighbour {path} stays NORMAL", rc == 0, f"rc={rc} {out}")

        # Negative self-test: the plist case must depend on the launchd class.
        mutant = tmp / "review-tier.py"
        src = TIER.read_text()
        cut = re.sub(r'\n    "launchd": re\.compile\(\n[^\n]*\),\n', "\n", src, count=1)
        check("mutation: the launchd class was removed from the copy", cut != src)
        mutant.write_text(cut)
        shutil.copy(HERE / "review-outcome-watch.py", tmp / "review-outcome-watch.py")
        rc, _ = run(tmp, PLIST, script=mutant)
        check("mutation: without the launchd class the plist case flips to 0", rc == 0, f"rc={rc}")

    if FAILS:
        print(f"FAIL: {len(FAILS)} case(s): {FAILS}")
        return 1
    print("PASS: review-tier --risk")
    return 0


if __name__ == "__main__":
    sys.exit(main())
