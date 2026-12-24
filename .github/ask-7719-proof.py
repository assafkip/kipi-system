"""Temporary: the evidence for ASK-7719, on GitHub's machines. Leaves the branch before the merge."""
import subprocess
import sys
from pathlib import Path

TP, IR, CI = (f"plugins/kipi-dsse/scripts/{n}.py" for n in ("ticket_passes", "issue_runner", "ci_reverify"))
LC, VY = "q-system/.q-system/scripts/receipts-ledger-check.py", ".github/workflows/verify.yml"
FLOW = ".github/workflows/ticket-passes.yml"
NEW = "plugins/kipi-dsse/scripts/test_ticket_passes.py"
SH = "q-system/.q-system/scripts/test/test-receipts-ledger-check.sh"

# (file, the decision as it is, the decision broken). One per decision point.
BREAKS = [
    (TP, 'keep = [e for e in r.stdout.split(b"\\0") if e and not e.split(b"\\t", 1)[1].startswith(RECORDS)]',
     'keep = [e for e in r.stdout.split(b"\\0") if e]'),
    (TP, "        if len(part) < 100:\n", "        if True:\n"),
    (TP, "    if len(rows) < total:\n", "    if False:\n"),
    (TP, 'return any(_step(j) == "failure" for j in jobs)', "return False"),
    (TP, 'if run.get("conclusion") == "success" and run.get("run_attempt") == 1:', 'if run.get("conclusion") == "success":'),
    (TP, '"judge_ok": bool(then) and (there == then or judge_at(repo, there) == judge_at(repo, then))', '"judge_ok": True'),
    (TP, "if not name or name[:3] != (tree, code, checks_digest):", "if False:"),
    (TP, 'if (run.get("path") or "").split("@")[0] != WORKFLOW_PATH or', "if"),
    (TP, 'or run.get("event") != "workflow_dispatch" \\\n            or', "\\\n            or"),
    (TP, '            or run.get("head_branch") != branch:\n        out', '            :\n        out'),
    (TP, 'if not facts["judge_ok"]:', "if False:"),
    (TP, 'if run.get("status") != "completed" or run.get("conclusion") != "success":', "if False:"),
    (TP, '    if run.get("run_attempt") != 1:\n', "    if False:\n"),
    (TP, 'if j.get("conclusion") == "success" and _step(j) == "success"}', 'if j.get("conclusion") == "success"}'),
    (TP, "    if passed < n or len(green) != len(jobs):\n", "    if False:\n"),
    (TP, "    if dirty:\n", "    if False:\n"),
    (TP, "    at.runs()       # before the push", "    # before the push"),
    (TP, "            raise NotThere(f\"commit {commit[:9]} is not pushed\") from exc\n", "            pass\n"),
    (TP, 'and judge_at(at.repo, run["head_sha"]) == at.judge ', ""),
    (TP, "named(r)[3] >= n and", ""),
    (TP, "    at.runs()           # a red one", "    # a red one"),
    (TP, '    if bad and all(_step(j) in (None, "skipped", "cancelled") for j in facts["jobs"]):\n', "    if False:\n"),
    (TP, '            raise NoAnswer(f"the passes did not end in', '            return record(waiting or {"id": 0})\n            raise NoAnswer(f"the passes did not end in'),
    (TP, "        except NoWorkflow:\n            return []\n", "        except NoWorkflow:\n            return ['x']\n"),
    (TP, "for t in (head, tree) if t)", "for t in (head,) if t)"),
    (TP, "for t in (head, tree) if t)", "for t in (tree,) if t)"),
    (TP, '                if all(r.get("status") == "completed" for r in runs):\n', "                if True:\n"),
    (TP, '        if said.get("where") != "github" and not slow:\n            return []\n', ""),
    (TP, '        if said.get("where") != "github":\n            return ["its', '        if False:\n            return ["its'),
    (TP, '        if len(said.get("counts") or []) != len(need):\n', "        if False:\n"),
    (TP, "        if n < floor:\n", "        if False:\n"),
    (TP, "            if here is not None and (not", "            if False and (not"),
    (TP, "for p in drift(tree)[:3]]", "for p in []]"),
    (TP, 'or _git(root, "cat-file", "-t", tree) != "tree"', ""),
    (TP, "digest(payload(asked)), n, branch)", "(named(read_run(repo, run_id, branch)['run']) or ('',) * 3)[2], n, branch)"),
    (TP, '!= os.environ["TREE"] or', '!= os.environ["TREE"] and'),
    (TP, 'if digest(os.environ["CHECKS"]) != os.environ["DIGEST"]:', "if False:"),
    (TP, 'if json.loads(os.environ["PASSES"]) != list(range(1, int(os.environ["COUNT"]) + 1)):', "if False:"),
    (TP, "        if r.returncode:\n", "        if False:\n"),
    (TP, 'elif want is not None and got.get("ran", 0) < want:', "elif False:"),
    (FLOW, "run-name: ticket passes ${{ inputs.tree }} ${{ inputs.code }}", "run-name: ticket passes ${{ inputs.tree }} ${{ inputs.tree }}"),
    (VY, "--base HEAD^1 --head HEAD^2", '--base "$BASE"'),
    (CI, 'said[-1].get("repeats")', 'said[0].get("repeats")'),
    (CI, '"--no-renames", f"{base}', '"--diff-filter=AM", f"{base}'),
    (CI, 'slow = (floor - 1) * sum(summary["seconds"][c] for c in go) > SLOW * ticket_passes.local_repeats_s()', "slow = False"),
    (CI, 'slow = (floor - 1) * sum(summary["seconds"][c] for c in go) > SLOW * ticket_passes.local_repeats_s()', "slow = True"),
    (IR, "    if not go or why_here:\n", "    if not go:\n"),
    (IR, 'return own, None, f"no answer from GitHub: {exc}", None', 'return [], None, "", "no answer"'),
    (IR, "    go = _github_checks(paths, own)\n    stay", "    go = list(own)\n    stay"),
    (IR, '    long = (depth["repeat_min"] - 1)', '    long = 1e9 + (depth["repeat_min"] - 1)'),
    (IR, "and not isinstance(at, ticket_passes.NoWorkflow) and", "and"),
    (IR, '"mac-only" if note.startswith(ONLY_HERE) else "no-answer"', "note"),
    (IR, "        receipt[\"repeats\"] = proof", "        pass"),
    (IR, '    if (fm.get("status") or "").strip() != "closed":\n        sys.stderr.write(f"{issue_id} is not', '    if False:\n        sys.stderr.write(f"{issue_id} is not'),
    (IR, "    if not go:\n        print(json", "    if False:\n        print(json"),
    (IR, '            if r.returncode or row["status"] == "refused":\n', "            if False:\n"),
    (LC, "    if set(rec) != REPEATS_KEYS[kind]:\n", "    if False:\n"),
    (LC, "    if not isinstance(kind, str) or kind not in REPEATS_KEYS:\n",
     "    kind = kind if kind in ('github', 'mac') else 'mac'\n    if not isinstance(rec, dict):\n"),
    (LC, "if k in rec and not number(rec[k])]", "if False]"),
    (LC, "FULL_SHA_RE.match(rec[k]))]", "True)]"),
    (LC, '    if kind == "mac" and rec["why"] not in REPEATS_WHY:\n', "    if False:\n"),
    (LC, 'and set(c) == {"ran", "skipped"}', ""),
    (LC, "and all(v is None or number(v) for v in c.values())", ""),
]


def tests(cwd=".", *more):
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-n", "4", "-p", "no:cacheprovider", NEW, *more], cwd=cwd,
                       capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def broken(path, good, bad):
    p = Path(path)
    s = p.read_text()
    if s.count(good) != 1:
        return f"BAD BREAK: found {s.count(good)} times"
    p.write_text(s.replace(good, bad))
    try:
        if path.endswith(".py") and subprocess.run([sys.executable, "-m", "py_compile", path], capture_output=True).returncode:
            return "BAD BREAK: does not compile"
        # A garbled title is never found, and every test would wait its 20 minutes for it.
        rc, out = tests(".", "-k", "names_a_run") if path == FLOW else tests()
        if rc == 0 and path == LC:
            r = subprocess.run(["bash", SH], capture_output=True, text=True)
            rc, out = r.returncode, r.stdout + r.stderr
        if rc == 0:
            return "SURVIVED"
        return "caught by " + "; ".join(x.split(" - ")[0].split("::")[-1] for x in out.splitlines()
                                        if x.startswith(("FAILED", "ERROR", "FAIL")))[:160]
    finally:
        p.write_text(s)


what = sys.argv[1]
if what == "new":
    rc, out = tests(".", "--durations=5")
    sh = subprocess.run(["bash", SH], capture_output=True, text=True)
    print(out[-9000:], sh.stdout[-2500:], sh.stderr[-1500:])
    sys.exit(rc or sh.returncode)
if what == "neighbours":
    names = ("test_ci_reverify", "test_issue_runner_verifiable_green", "test_size_class_depth", "test_worker_ticket_road",
             "test_receipt_finding_class", "test_ledger_fragments_close")
    files = [f"plugins/kipi-dsse/scripts/{n}.py" for n in names if Path(f"plugins/kipi-dsse/scripts/{n}.py").exists()]
    sys.exit(subprocess.run([sys.executable, "-m", "pytest", "-q", "-n", "4", *files,
                             "q-system/.q-system/tests/test_problem_classes.py"]).returncode)
if what == "old":           # the reproducers on PR #1569's own code: every one must be red
    subprocess.run("mkdir /tmp/v1 && git archive c3fbda01c | tar -x -C /tmp/v1", shell=True, check=True)
    Path("/tmp/v1", NEW).write_text(Path(NEW).read_text())
    rc, out = tests("/tmp/v1", "-k", "faulty", "-rA", "--tb=line")
    lines = [x for x in out.splitlines() if x.startswith(("PASSED", "FAILED", "ERROR"))]
    print("\n".join(lines), out.splitlines()[-1])
    sys.exit(0 if lines and all(x.startswith("FAILED") for x in lines) else 1)
AGAIN = {31, 32, 43, 57, 61, *range(0, 63, 4)}      # the rest was caught on 5e0139e6e
k, of = map(int, sys.argv[2].split("/"))
lost = 0
if tests()[0] or subprocess.run(["bash", SH], capture_output=True).returncode:
    sys.exit("the unbroken code is not green, so no break would show anything")
for i, (path, good, bad) in enumerate(BREAKS):
    if i in AGAIN and i % of == k:
        got = broken(path, good, bad)
        lost += not got.startswith("caught")
        print(f"{i:2} {Path(path).name}: {bad.strip()[:70]!r}: {got}", flush=True)
sys.exit(1 if lost else 0)
