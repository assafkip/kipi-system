#!/usr/bin/env python3
"""review-replay/score.py: labelled style, majority of samples, unlabelled refusal (ASK-6757).

Pass 3 of the ASK-6627 replay failed criterion (c) on a word regex that counted real
majors as style, scored on one sample per round. These cases pin the two decisions
that replaced it, each on a fixture pass dir in a temp dir (never the live replay dir):
  1. a finding with no style|substance label makes score.py refuse (exit 2)
  2. a round is scored on the majority of its samples (approval 2 of 3, low-median style)
  3. a round short of its samples (crashed or truncated) is MISSING, never scored

Run: python3 q-system/.q-system/scripts/test/test_review_replay_score.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

SCORE = Path(__file__).resolve().parents[1] / "review-replay" / "score.py"
FAILS: list[str] = []

APPROVE = ("APPROVE", [])
NITS = ("APPROVE WITH NITS", ["minor|help text says --foo, flag is --bar|a.py:3"])
BLOCK = ("REQUEST CHANGES", ["major|a message reads an unset var under set -u, exit 2 becomes 1|b.sh:9"])
STYLE2 = ("APPROVE WITH NITS", ["minor|docstring names the old flag|c.py:1", "minor|typo in log line|c.py:2"])

# pr 1: new arm approves in 2 of 3 samples -> yes. pr 2: 1 of 3 -> no.
SAMPLES = {
    ("1", "old"): [BLOCK, BLOCK, BLOCK],
    ("1", "new"): [APPROVE, NITS, BLOCK],
    ("2", "old"): [STYLE2, STYLE2, NITS],
    ("2", "new"): [NITS, BLOCK, BLOCK],
}


def write_pass(root: Path) -> Path:
    d = root / "out" / "pass9"
    d.mkdir(parents=True)
    (root / "set.tsv").write_text("1\t1\taaa\t-\t-\n2\t1\tbbb\t-\t-\n")
    for (pr, arm), samples in SAMPLES.items():
        for k, (verdict, findings) in enumerate(samples, 1):
            body = {"verdict": verdict, "counts": {}, "findings": findings}
            (d / f"pr{pr}-r1-{arm}-s{k}.md.json").write_text(json.dumps(body))
    return d


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCORE), *args], capture_output=True, text=True, timeout=60)


def label_all(d: Path, drop: int = 0) -> None:
    rows = [l for l in run(str(d), "--template").stdout.splitlines() if not l.startswith("#")]
    out = []
    for row in rows[drop:]:
        key, _, finding = row.split("\t", 2)
        label = "substance" if finding.startswith("major|") else "style"
        out.append(f"{key}\t{label}\t{finding}")
    (d / "labels.tsv").write_text("\n".join(out) + "\n")


def check(name: str, ok: bool, detail: str) -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {name}")
    if not ok:
        FAILS.append(name)
        print(f"     {detail[:600]}")


def case_unlabelled_refusal(root: Path) -> None:
    d = write_pass(root / "u")
    label_all(d, drop=1)
    p = run(str(d))
    check("one unlabelled finding -> exit 2, REFUSED, no score lines",
          p.returncode == 2 and "REFUSED: 1 finding" in p.stderr and "(c)" not in p.stdout,
          f"rc={p.returncode} err={p.stderr} out={p.stdout}")


def case_majority(root: Path) -> None:
    d = write_pass(root / "m")
    label_all(d)
    p = run(str(d))
    lines = {l.split(" |")[0]: l for l in p.stdout.splitlines() if l.startswith("#")}
    check("labelled pass scores, rc 0", p.returncode == 0, f"rc={p.returncode} err={p.stderr}")
    check("2 of 3 new approvals -> round approves", lines.get("#1 R1", "").endswith("| yes"), str(lines))
    check("1 of 3 new approvals -> round does not approve", lines.get("#2 R1", "").endswith("| no"), str(lines))
    # pr 2 old style per sample is 2, 2, 1 -> majority 2; new is 1, 0, 0 -> 0.
    check("style is the majority count, from labels", "(c) labelled style findings (majority of samples): old 2, new 0," in p.stdout
          and "style=2 n=3" in lines.get("#2 R1", ""), p.stdout)


def case_partial_round(root: Path) -> None:
    # PR #1080 review round 1 major: 2 of 3 new samples crashed (one gone, one truncated)
    # and the survivor approved; scored as 1-of-1 it flipped the round to "yes".
    d = write_pass(root / "p")
    (d / "pr2-r1-new-s2.md.json").unlink()
    (d / "pr2-r1-new-s3.md.json").write_text('{"verdict": "REQ')
    (d / "pr2-r1-new-s1.md.json").write_text(json.dumps({"verdict": "APPROVE", "counts": {}, "findings": []}))
    label_all(d)
    p = run(str(d))
    check("a round short of its samples is MISSING, not scored, no traceback",
          p.returncode == 0 and "#2 R1 (old 3/3, new 1/3)" in p.stdout and "\n#2 R1 |" not in p.stdout,
          f"rc={p.returncode} err={p.stderr[-300:]} out={p.stdout}")


def case_killed_after_first_loop(root: Path) -> None:
    # PR #1080 review round 2: a pass killed after sample 1 holds s1 everywhere. Inferring
    # the sample count from that read it as a complete 1-sample pass, and zero scored
    # rounds still printed "(c) ... drop 100% -> PASS".
    d = write_pass(root / "k")
    for f in list(d.glob("*-s2.md.json")) + list(d.glob("*-s3.md.json")):
        f.unlink()
    label_all(d)
    p = run(str(d))
    check("s1-only pass -> exit 3 REFUSED, every round MISSING, no criterion line",
          p.returncode == 3 and "REFUSED: no round has 3 samples" in p.stderr and "PASS" not in p.stdout,
          f"rc={p.returncode} err={p.stderr} out={p.stdout}")


def main() -> int:
    print("test_review_replay_score.py")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        case_unlabelled_refusal(root)
        case_majority(root)
        case_partial_round(root)
        case_killed_after_first_loop(root)
    print(f"\n{'FAIL' if FAILS else 'PASS'}: {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
