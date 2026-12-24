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
  tools     an approval of code counts only from a read with tools that ran a command
            (ASK-7844: PR 1569's real record and paths; exit 12)
  errors    no paths fails closed (exit 2, never 0)
  mutation  remove the launchd class from a copy of the script: the plist case
            must flip to exit 0, or this test proves nothing
"""
import json
import os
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

        # PR 1569, merged 2026-12-23 on this record: Kimi without tools, a change of code.
        # Its paths touch no risk class, so nothing but this rule stood in the way.
        code = ["plugins/kipi-dsse/scripts/issue_runner.py", "plugins/kipi-dsse/commands/issue-verify.md"]
        kimi = {"head_sha": SHA, "usable": True, "verdict": "APPROVE WITH NITS",
                "reviewed_by": "bedrock:us.moonshotai.kimi-k3.1"}
        rc, out = run(tmp, code, primary_record=record(tmp, "k.json", **kimi))
        check("tools: PR 1569, code approved by a seat without tools", rc == 12
              and "has no tools" in out.get("signal", ""), f"rc={rc} out={out}")
        rc, _ = run(tmp, DOCS, primary_record=record(tmp, "k.json", **kimi))
        check("tools: the same seat may approve a text-only change", rc == 0, f"rc={rc}")
        rc, _ = run(tmp, ["tests/fixtures/input.md"], primary_record=record(tmp, "k.json", **kimi))
        check("tools: test input is code, whatever its suffix", rc == 12, f"rc={rc}")
        for name, extra, want in (
                ("Kimi started with its tools and ran 30 commands", {"tools": True, "commands": 30}, 0),
                ("a seat with tools that ran no command", {"tools": True, "commands": 0}, 12),
                ("a count nothing could make", {"tools": True, "commands": None}, 0),
                ("Opus, a record from before the fields", {"reviewed_by": "claude-opus-5"}, 0),
                ("the light lane, admitted by its own rule", {"reviewed_by": "light-lane"}, 0)):
            rc, out = run(tmp, code, primary_record=record(tmp, "k.json", **{**kimi, **extra}))
            check(f"tools: {name}", rc == want, f"rc={rc} want {want} out={out}")
        idle = record(tmp, "idle.json", head_sha=SHA, usable=True, verdict="APPROVE",
                      reviewed_by="claude:opus", tools=True, commands=0)
        rc, _ = run(tmp, PLIST, primary_record=prim, second_record=idle)
        check("tools: a second seat that ran no command is no second signal", rc == 11, f"rc={rc}")

        # The count itself: Codex prints its session, Claude's is read from its session file.
        def count(text, mark="/ctx.abc", home=tmp):
            (tmp / "review.md").write_text(text)
            r = subprocess.run([sys.executable, str(TIER), "--seat-commands", str(tmp / "review.md"),
                                "--prompt-mark", mark, "--review-root", "/x/trees/a_b__pr-1"],
                               capture_output=True, text=True, timeout=60, env={**os.environ, "HOME": str(home)})
            return r.stdout.strip()
        check("count: no session store, no answer", count("prose") == "", count("prose"))
        store = tmp / ".claude" / "projects" / "-x-trees-a-b--pr-1"
        store.mkdir(parents=True)
        (store / "s.jsonl").write_text('{"text":"read /ctx.abc/pr.diff"}\n' + '{"type":"tool_use","name":"Bash"}\n' * 3)
        (store / "other.jsonl").write_text('{"text":"/ctx.zzz"}\n{"type":"tool_use","name":"Bash"}\n')
        check("count: only this run's session", count("prose") == "3", count("prose"))
        check("count: a review with no session of its own ran nothing", count("prose", "/ctx.none") == "0")
        codex = "OpenAI Codex v0.153.4\nexec\nls\nexec\npytest\n"
        check("count: Codex prints each command", count(codex) == "2", count(codex))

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
