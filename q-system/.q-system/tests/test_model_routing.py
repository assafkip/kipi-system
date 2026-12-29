"""Model routing is data the code reads (ASK-4013).

Founder, 2026-11-08, verbatim: "I want you to evaluate what kind of tickets can go
to sonnet and what kind of tickets can stay on Opus and make that a rule in code".
His concern, verbatim: "it's probably not going to create as good as code solutions
for open PRS and tickets".

Why this shape: before ASK-4013 the model was a literal in three call sites
(linear-worker.sh SECOND_RUNNER_FALLBACK, pr-review-agent.sh CLAUDE_MODEL,
linear-alert-triage.py TRIAGE_MODEL), the worker's main run named none and took
whatever ANTHROPIC_MODEL its parent exported (claude-opus-5 under dispatch, the
settings default "opus" alias by hand), and the reviewer's real model came from a
plist env var. Four places, three mechanisms, no evidence attached to any of them.
Now one table (q-system/.q-system/model-routing.json) says which job class runs on
which model and carries the evidence per row, and model_route.py is the only
reader. This test fails when a governed call site names a model directly again.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

QS = Path(__file__).resolve().parents[1]
SCRIPTS = QS / "scripts"
TABLE = QS / "model-routing.json"
sys.path.insert(0, str(SCRIPTS))
import model_route  # noqa: E402

# The call sites the table governs. Each must read model_route.py and name no model.
GOVERNED = ("linear-worker.sh", "pr-review-agent.sh", "linear-alert-triage.py",
            "linear-route-decide.py")
MODEL_ID = re.compile(r"claude-(?:opus|sonnet|haiku|fable)-\d")


def literal_sites(path_name: str, text: str) -> list:
    """Code lines (whole-line comments skipped) that name a model id."""
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if MODEL_ID.search(s):
            hits.append(f"{path_name}:{n}: {s[:120]}")
    if path_name.endswith(".py"):
        # docstrings may cite a model in prose; only string constants that are code count
        import ast
        tree = ast.parse(text)
        docs = set()
        for node in ast.walk(tree):
            body = getattr(node, "body", None)
            if isinstance(body, list) and body and isinstance(body[0], ast.Expr) \
                    and isinstance(body[0].value, ast.Constant):
                docs.add(body[0].value.lineno)
        code = {node.lineno for node in ast.walk(tree)
                if isinstance(node, ast.Constant) and isinstance(node.value, str)
                and MODEL_ID.search(node.value) and node.lineno not in docs}
        hits = [h for h in hits if int(h.split(":")[1]) in code]
    return hits


class Classify(unittest.TestCase):
    """Cases are real tickets; the comment names the PR the file list came from."""

    def cls(self, files, repo="kipi-system", text=""):
        return model_route.classify(repo=repo, files=files, text=text)

    def test_dispatcher_worker_reviewer_paths(self):
        self.assertEqual(self.cls(["q-system/.q-system/scripts/linear-worker.sh"]), "dispatcher-worker")
        self.assertEqual(self.cls(["kipi-dispatch.sh", "q-system/.q-system/scripts/test/test-x.sh"]), "dispatcher-worker")
        self.assertEqual(self.cls(["q-system/.q-system/scripts/pr-review-agent.sh"]), "dispatcher-worker")

    def test_guards_and_hooks_outrank_everything(self):
        self.assertEqual(self.cls(["q-system/hooks/destructive-op-deny.sh"]), "guards-hooks")
        self.assertEqual(self.cls([".claude/settings.json"]), "guards-hooks")
        self.assertEqual(self.cls(["q-system/.q-system/scripts/merge-bypass-gate.py"]), "guards-hooks")
        # a client repo touching a hook is still a guard change first
        self.assertEqual(self.cls(["q-system/hooks/x.sh"], repo="client-path"), "guards-hooks")

    def test_every_wired_hook_is_a_guard_change(self):
        # PR #664 round 1, major: a name matcher missed 38 of the 50 hook scripts
        # .claude/settings.json wires (*-lint.py, *-check.py, *-door.py). The
        # reviewer's reproducer, against the repo's own config.
        txt = (QS.parents[1] / ".claude" / "settings.json").read_text()
        wired = sorted(set(re.findall(r"q-system/\.q-system/[A-Za-z0-9_./-]+\.(?:py|sh)", txt)))
        self.assertGreater(len(wired), 20)
        miss = [p for p in wired if self.cls([p]) != "guards-hooks"]
        self.assertEqual(miss, [])

    def test_a_newly_wired_hook_is_picked_up_from_the_config(self):
        # negative self-test: the same file is single-code-file until a config runs it
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".claude").mkdir()
            (root / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [
                {"type": "command", "command": 'python3 "$CLAUDE_PROJECT_DIR/q-system/x/plain-name.py"'}]}]}}))
            (root / "plugins" / "p" / "hooks").mkdir(parents=True)
            (root / "plugins" / "p" / "hooks" / "hooks.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [
                {"type": "command", "command": 'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/also-plain.py"'}]}]}}))
            hooks = model_route.wired_hooks(root)
            self.assertEqual(hooks, {"q-system/x/plain-name.py", "plugins/p/scripts/also-plain.py"})
            self.assertEqual(model_route.classify(files=["q-system/x/plain-name.py"], hooks=hooks), "guards-hooks")
            self.assertEqual(model_route.classify(files=["plugins/p/scripts/also-plain.py"], hooks=hooks), "guards-hooks")
            self.assertEqual(model_route.classify(files=["q-system/x/plain-name.py"], hooks=set()), "single-code-file")

    def test_concurrency_from_the_ticket_text(self):
        self.assertEqual(self.cls(["q-system/.q-system/scripts/board_rows.py"],
                                  text="the ledger write races a second worker; take a flock"),
                         "concurrency-locks")
        # name tokens are anchored: "claim" inside a longer word is not a lock
        self.assertNotEqual(model_route.classify(files=["a/reclaimer.py"], hooks=set()), "concurrency-locks")

    def test_client_repo(self):
        # ASK-767, a client engagement's PR: a test-only change, still client work first
        self.assertEqual(self.cls(["tests/test_open_loops_skip.py"], repo="client-path"), "client-repo")
        # the CLI derives client-path from the checkout, never from a named slug
        with tempfile.NamedTemporaryFile("w", suffix=".files", delete=False) as fh:
            fh.write("src/collector.py\n")
        out = subprocess.run([sys.executable, str(SCRIPTS / "model_route.py"), "pick", "--job", "review", "--seat", "claude",
                              "--files-from", fh.name, "--tree",
                              "/Users/x/projects/consulting/projects/example_instance"],
                             capture_output=True, text=True)
        Path(fh.name).unlink()
        self.assertIn("class=client-repo", out.stderr)

    def test_code_size_classes(self):
        # ASK-2388, kipi-system PR #500: one script plus its test
        self.assertEqual(self.cls(["q-system/.q-system/scripts/change-size.py",
                                   "q-system/.q-system/tests/test_change_size.py"]), "single-code-file")
        self.assertEqual(self.cls(["a/x.py", "b/y.sh"]), "multi-code-file")

    def test_non_code_classes(self):
        self.assertEqual(self.cls(["q-system/.q-system/tests/test_open_loops.py"]), "test-only")
        self.assertEqual(self.cls(["q-system/.q-system/heartbeat-jobs.json"]), "config-data")
        self.assertEqual(self.cls(["docs/autonomous-systems.md"]), "docs-text")

    def test_no_file_list_is_unknown(self):
        self.assertEqual(self.cls([]), "unknown")

    def test_dor_file_list_is_parsed(self):
        dor = ("## Definition of Ready\n\n* **Outcome:** x\n"
               "* **Files:** `q-system/.q-system/scripts/open-loops.py` (read-only), "
               "and `q-system/.q-system/tests/test_open_loops.py`.\n* **Check:** y\n")
        self.assertEqual(model_route.dor_files(dor), ["q-system/.q-system/scripts/open-loops.py",
                                                      "q-system/.q-system/tests/test_open_loops.py"])
        self.assertEqual(model_route.dor_files("no files line here"), [])

    def test_bare_field_dor_never_reads_not_doing(self):
        # PR #664 round 1, minor: the reviewer's shape. A bare **Files:** field with
        # no bullet; the first parser read on into **Not doing:** and routed by a
        # path the ticket is told not to touch.
        dor = ("## Definition of Ready\n\n**Outcome:** stop the open-loops writer from racing\n\n"
               "**Files:** `q-system/.q-system/scripts/open-loops.py`\n"
               "**Not doing:** `q-system/hooks/destructive-op-deny.sh`\n"
               "**Check:** `python3 q-system/.q-system/tests/test_open_loops.py`\n")
        self.assertEqual(model_route.dor_files(dor), ["q-system/.q-system/scripts/open-loops.py"])


class Table(unittest.TestCase):
    def setUp(self):
        self.t = json.loads(TABLE.read_text())

    def test_every_routed_row_has_a_model_and_evidence(self):
        for job, spec in self.t["jobs"].items():
            rows = spec.get("classes", {"*": spec})
            for cls, row in rows.items():
                self.assertIn(row.get("model"), self.t["known_models"], f"{job}/{cls}")
                self.assertTrue((row.get("evidence") or "").strip(), f"{job}/{cls} has no evidence")

    def test_code_jobs_cover_every_class(self):
        names = [c["name"] for c in self.t["classes"]] + ["unknown"]
        for job in ("worker", "review"):
            self.assertEqual(sorted(self.t["jobs"][job]["classes"]), sorted(names), job)

    def test_default_is_opus(self):
        self.assertIn("opus", self.t["default"])

    def test_risky_classes_stay_on_opus(self):
        for job in ("worker", "review"):
            for cls in ("guards-hooks", "dispatcher-worker", "concurrency-locks", "unknown"):
                self.assertIn("opus", self.t["jobs"][job]["classes"][cls]["model"], f"{job}/{cls}")

    def test_no_row_leaves_opus_until_the_bar_is_enforced_in_code(self):
        # PR #664 round 2, minor: the decision rule's sample bar lived only in
        # prose, so a one-key edit could route a class to Sonnet on 2 samples with
        # CI green. Until ASK-4038 makes model_route compute a row from measured
        # evidence, every row of every job is Opus, and this test is the bar.
        for job, spec in self.t["jobs"].items():
            rows = spec.get("classes", {"*": spec})
            for cls, row in rows.items():
                self.assertIn("opus", row["model"], f"{job}/{cls} left Opus with no evidence check in code")

    def test_a_hook_wired_only_in_the_settings_template_is_a_guard(self):
        # PR #664 round 2, minor: miyo-session-pull.py is wired only in
        # settings-template.json, which is what instances install.
        hooks = model_route.wired_hooks(QS.parents[1])
        self.assertIn("q-system/.q-system/scripts/miyo-session-pull.py", hooks)

    def test_unreadable_table_floor_is_the_table_default(self):
        # the floor is the only literal outside the table; it must not drift from it
        self.assertEqual(model_route.FLOOR, self.t["default"])


RECEIPT_KEYS = ("job", "class", "model", "samples", "verdict", "measured_at", "method")


def receipt_allows(job, cls, model, receipts_dir):
    """True only for a whole receipt naming this job, class and model, 10+ samples, no-worse."""
    try:
        r = json.loads((Path(receipts_dir) / f"{job}__{cls}.json").read_text())
    except (OSError, ValueError):
        return False
    return (isinstance(r, dict) and all(k in r for k in RECEIPT_KEYS)
            and (r["job"], r["class"], r["model"]) == (job, cls, model)
            and isinstance(r["samples"], int) and r["samples"] >= 10
            and r["verdict"] == "no-worse" and str(r["method"]).strip() != ""
            and re.match(r"^\d{4}-\d{2}-\d{2}$", str(r["measured_at"])) is not None)


def off_opus_without_receipt(table, pick, receipts_dir):
    return [f"{job}/{cls} -> {pick(job, cls)}"
            for job in ("worker", "review") for cls in table["jobs"][job]["classes"]
            if "opus" not in pick(job, cls) and not receipt_allows(job, cls, pick(job, cls), receipts_dir)]


class QualityReceipt(unittest.TestCase):
    """RULE-2026-11-13-B. Founder, 2026-11-13, verbatim: "its critical that we dont use
    sonnet if the quality of the work is not as good." Reviewers are Opus (relayed
    2026-11-12). Every worker and review class resolves, through model_route.pick (the
    path the call sites take), to Opus unless a quality receipt for that job and class
    sits at the table's quality_receipts.path. None exists on 2026-11-13, so today this
    pins Opus. ASK-4038's both-models test writes receipts; when the first lands it also
    relaxes test_no_row_leaves_opus_until_the_bar_is_enforced_in_code to this rule."""

    def test_every_code_class_resolves_to_opus_unless_a_receipt_holds(self):
        t = json.loads(TABLE.read_text())
        d = QS.parents[1] / t["quality_receipts"]["path"]
        self.assertEqual(off_opus_without_receipt(t, model_route.pick, d), [])
        self.assertTrue(any(f.startswith("2026-11-13, verbatim: \"its critical") for f in t["founder"]))

    def test_negative_self_test_only_a_whole_receipt_counts(self):
        t = json.loads(TABLE.read_text())
        sonnet_docs = lambda job, cls: "claude-sonnet-5-5" if (job, cls) == ("worker", "docs-text") \
            else model_route.pick(job, cls)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(off_opus_without_receipt(t, sonnet_docs, tmp), ["worker/docs-text -> claude-sonnet-5-5"])
            good = {"job": "worker", "class": "docs-text", "model": "claude-sonnet-5-5", "samples": 10,
                    "verdict": "no-worse", "measured_at": "2026-12-01", "method": "same tickets on both models, blind judge"}
            p = Path(tmp) / "worker__docs-text.json"
            p.write_text(json.dumps(good))
            self.assertEqual(off_opus_without_receipt(t, sonnet_docs, tmp), [])
            for k, v in (("samples", 9), ("verdict", "thin"), ("model", "claude-sonnet-5"), ("method", " "),
                         ("class", "test-only"), ("measured_at", "soon")):
                p.write_text(json.dumps(dict(good, **{k: v})))
                self.assertFalse(receipt_allows("worker", "docs-text", "claude-sonnet-5-5", tmp), k)
            p.write_text("{not json")
            self.assertFalse(receipt_allows("worker", "docs-text", "claude-sonnet-5-5", tmp))


class Pick(unittest.TestCase):
    def test_known_job_and_class(self):
        t = json.loads(TABLE.read_text())
        self.assertEqual(model_route.pick("worker", "dispatcher-worker"),
                         t["jobs"]["worker"]["classes"]["dispatcher-worker"]["model"])

    def test_unknown_job_or_class_falls_to_default(self):
        t = json.loads(TABLE.read_text())
        self.assertEqual(model_route.pick("no-such-job"), t["default"])
        self.assertEqual(model_route.pick("worker", "no-such-class"),
                         t["jobs"]["worker"]["classes"]["unknown"]["model"])

    def test_unreadable_table_fails_toward_opus(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "model-routing.json"
            bad.write_text("{not json")
            self.assertIn("opus", model_route.pick("worker", "docs-text", table_path=bad))


class CallSites(unittest.TestCase):
    def test_governed_sites_name_no_model(self):
        hits = []
        for name in GOVERNED:
            hits += literal_sites(name, (SCRIPTS / name).read_text())
        self.assertEqual(hits, [], "a governed call site names a model; read it from model_route.py")

    def test_governed_sites_read_the_table(self):
        for name in GOVERNED:
            self.assertTrue("model_route" in (SCRIPTS / name).read_text(), f"{name} does not read model_route")

    def test_worker_main_run_passes_a_model(self):
        text = (SCRIPTS / "linear-worker.sh").read_text()
        # The main run goes through the fleet door since ASK-4311
        # (`$FLEET_CLAUDE -p`), which is still a claude -p call.
        main = [l for l in text.splitlines()
                if ('claude -p \\"\\$1\\"' in l or '$FLEET_CLAUDE -p \\"\\$1\\"' in l)
                and not l.strip().startswith("#")]
        self.assertEqual(len(main), 1, "expected exactly one main-run claude -p line")
        self.assertIn("--model", main[0])

    def test_the_retired_reviewer_env_is_read_and_set_nowhere(self):
        # The 2026-09-28 Sonnet reviewer lived in this env var, set in the dispatch plist
        # and copied into the hosted workflow. A var that still overrode the table would
        # make the table decoration. The installed plist may still export it: inert.
        root = QS.parents[1]
        for rel in ("q-system/.q-system/scripts/pr-review-agent.sh",
                    "q-system/.q-system/scripts/com.kipi.dispatch.plist",
                    ".github/workflows/reviewer-hosted.yml"):
            code = [l for l in (root / rel).read_text().splitlines()
                    if "KIPI_REVIEW_CLAUDE_MODEL" in l and not l.strip().startswith(("#", "<!--"))]
            self.assertEqual(code, [], rel)

    def test_negative_self_test_the_lint_catches_a_literal(self):
        # A lint that cannot fail is not a lint: plant each shape it must catch.
        self.assertTrue(literal_sites("x.sh", 'M="${X:-claude-opus-5}"\n'))
        self.assertTrue(literal_sites("x.sh", "claude -p --model claude-sonnet-5-5 hi\n"))
        self.assertTrue(literal_sites("x.py", 'TRIAGE_MODEL = "claude-opus-5"\n'))
        self.assertFalse(literal_sites("x.sh", "# claude-opus-5 was the old pin\n"))
        self.assertFalse(literal_sites("x.py", '"""docstring naming claude-opus-5"""\nX = 1\n'))


def names_its_model(path_name: str, text: str) -> list:
    """Why a call-site file is NOT on the CLI default, or [] when nothing pins it.

    A model is named by `--model` in code, by the routing table, by a lean_call
    `job=`, or by an ANTHROPIC_MODEL pin the file sets itself. Measured
    2026-11-08: the lean jobs (DoR drafter, fleet triage, lesson distill) named
    none, and with no settings loaded the CLI picked claude-opus-5-5 for them."""
    return [] if bare_calls(path_name, text) else ["every call names its model"]


def bare_calls(path_name: str, text: str) -> list:
    """The `claude -p` calls in one file that name no model, as 'file:line'.

    PER CALL, not per file (PR #664 round 4, major): the first cut matched a
    string anywhere in the file, so stripping --model from a real call stayed
    green. Python: every function (or the module body) that builds an argv list
    holding "-p" must also hold "--model" in that same scope, or pass lean_call a
    job=, or set ANTHROPIC_MODEL for the call's env there. Shell: every non-comment line that runs `claude -p` carries --model,
    unless the file exports ANTHROPIC_MODEL itself (an env pin, still a pin)."""
    bare = []
    if path_name.endswith(".py"):
        import ast
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return [f"{path_name}:unparseable"]
        root = QS.parents[1]
        sys.path.insert(0, str(root / "plugins" / "kipi-core"))
        from voiceloop import call_sites as cs  # noqa: E402
        other = cs.other_program_argvs(tree)
        scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        top = ast.Module(body=[n for n in tree.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))],
                         type_ignores=[])
        for scope in scopes + [top]:
            nodes = list(ast.walk(scope))
            argvs = [n for n in nodes if isinstance(n, (ast.List, ast.Tuple))
                     and any(isinstance(e, ast.Constant) and e.value == "-p" for e in n.elts)
                     and id(n) not in other]
            if not argvs:
                continue
            consts = {n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            jobs = any(k.arg == "job" for n in nodes if isinstance(n, ast.Call) for k in n.keywords)
            # an env pin set in the same scope (env["ANTHROPIC_MODEL"] = ..., setdefault) is a pin too
            if "--model" not in consts and "ANTHROPIC_MODEL" not in consts and not jobs:
                bare.append(f"{path_name}:{argvs[0].lineno}")
        return bare
    pinned = re.search(r"(?m)^\s*export\s+ANTHROPIC_MODEL=", text)
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        # `$FLEET_CLAUDE -p` and `fleet-claude.sh -p` are claude calls too
        # (ASK-4311): the door execs `claude -p` with the same arguments, and a
        # matcher blind to it would stop checking the worker and the reviewer.
        if s.startswith("#") or not re.search(
                r"(\bclaude|\$\{?FLEET_CLAUDE\}?|fleet-claude\.sh)\s+-p\b", s):
            continue
        if "--model" not in s and not pinned and not s.startswith(("echo ", "say ", "log ")):
            bare.append(f"{path_name}:{n}")
    return bare


class EveryCallNamesAModel(unittest.TestCase):
    """Coordinator, 2026-11-08: a fleet `claude -p` with no --model runs on the CLI
    default. The literal lint above catches a direct id; this catches the missing one."""

    def test_every_claude_p_call_site_names_its_model(self):
        root = QS.parents[1]
        sys.path.insert(0, str(root / "plugins" / "kipi-core"))
        from voiceloop import call_sites as cs
        sites = sorted(cs.call_sites(root))
        self.assertGreater(len(sites), 10, "the detector found no population; a silent scan is not coverage")
        bare = [rel for rel in sites if not names_its_model(rel, (root / rel).read_text(errors="replace"))]
        self.assertEqual(bare, [], "these claude -p call sites run on the CLI default")

    def test_git_commit_tree_tail_is_not_bare_but_a_real_call_still_is(self):
        git_text = '''import subprocess


def _git_bytes(cwd, *args, stdin=None, env=None):
    try:
        r = subprocess.run(["git", "--no-replace-objects", "-C", cwd, *args], input=stdin, env=env)
    except subprocess.TimeoutExpired:
        raise Keep(f"check failed (git {args[0]} timed out)") from None
    return r.stdout


def salvage(wt, tree, proof):
    args = ["commit-tree", tree, "-p", proof.head]
    for lost in proof.lost:
        args += ["-p", lost]
    args += ["-m", f"kept from {wt}"]
    return _git_bytes(wt, *args, env=None).decode().strip()
'''
        self.assertEqual(bare_calls("x.py", git_text), [])
        claude_text = git_text + 'def bare(prompt):\n    subprocess.run(["claude", "-p", prompt])\n'
        self.assertTrue(bare_calls("x.py", claude_text))

    def test_every_lean_call_names_a_job(self):
        # lean_call is the chokepoint for background calls; each caller names its row
        import ast
        bare = []
        for py in sorted(SCRIPTS.glob("*.py")):
            if py.name == "lean_call.py":
                continue
            tree = ast.parse(py.read_text())
            for n in ast.walk(tree):
                if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "run"
                        and isinstance(n.func.value, ast.Name) and n.func.value.id == "lean_call"
                        and not any(k.arg == "job" for k in n.keywords)):
                    bare.append(f"{py.name}:{n.lineno}")
        self.assertEqual(bare, [])

    def test_lean_call_job_adds_the_rows_model(self):
        import lean_call
        seen = {}

        def fake(argv, **kw):
            seen["argv"] = argv
            return subprocess.CompletedProcess(argv, 0, "", "")
        orig = lean_call.subprocess.run
        lean_call.subprocess.run = fake
        try:
            lean_call.run(["claude", "-p", "hi"], job="dor-drafting", capture_output=True, text=True)
        finally:
            lean_call.subprocess.run = orig
        argv = seen["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], model_route.pick("dor-drafting"))
        for job in ("dor-drafting", "fleet-triage", "lesson-distill", "lesson-verify", "on-demand"):
            self.assertIn(job, json.loads(TABLE.read_text())["jobs"], job)

    def test_negative_self_test_a_bare_call_is_caught(self):
        self.assertEqual(names_its_model("x.py", 'import subprocess\nsubprocess.run(["claude", "-p", "hi"])\n'), [])
        self.assertEqual(names_its_model("x.sh", 'claude -p "hi"\n# --model claude-x only in a comment\n'), [])
        self.assertTrue(names_its_model("x.py", 'lean_call.run(["claude", "-p", "x"], job="fleet-triage")\n'))
        self.assertTrue(names_its_model("x.sh", 'claude -p "$1" --model "$M"\n'))

    def test_negative_self_test_stripping_a_real_calls_model_is_caught(self):
        # PR #664 round 4, major: the reviewer's own mutation. A file-level match
        # stayed green with --model gone from a real call; per call, it goes red.
        agent = (SCRIPTS / "pr-review-agent.sh").read_text()
        self.assertIn("$FLEET_CLAUDE -p --model '$CLAUDE_MODEL'", agent)
        self.assertTrue(bare_calls("pr-review-agent.sh", agent.replace(
            "$FLEET_CLAUDE -p --model '$CLAUDE_MODEL'", "$FLEET_CLAUDE -p")))
        distill = (SCRIPTS / "lessons-distill.py").read_text()
        self.assertTrue(bare_calls("lessons-distill.py", distill.replace('job="lesson-distill"', 'timeout2=1')))
        # a second call in a file that already names a model elsewhere is still caught
        two = ('def a():\n    run(["claude", "-p", "x", "--model", "m"])\n'
               'def b():\n    run(["claude", "-p", "y"])\n')
        self.assertEqual(bare_calls("two.py", two), ["two.py:4"])


class SmallDiffRow(unittest.TestCase):
    """ASK-6627, founder lean ruling 2026-12-08: a small change gets the small-diff row.
    The row is held to RULE-2026-11-13-B like every other: non-Opus only with a receipt."""

    DOC = "--- a/x.md\n+++ b/x.md\n@@\n-old line\n+new line\n"
    LOGIC = "--- a/x.sh\n+++ b/x.sh\n@@\n+if [ -z \"$a\" ]; then\n+  exit 1\n+fi\n"

    def setUp(self):
        self.t = json.loads(TABLE.read_text())

    def test_a_diff_that_removes_enforcement_is_not_small(self):
        for gone in ('-    assert x == 1\n', '-if [ -z "$a" ]; then\n', '-    if ok and fine:\n'):
            diff = "--- a/x\n+++ b/x\n@@\n" + gone + "+    pass\n"
            self.assertFalse(model_route.small_diff(diff, 30), gone)
        self.assertTrue(model_route.small_diff(self.DOC, 30))  # control: prose in and out is small
        self.assertNotIn("test-only", self.t["jobs"]["review"]["small_diff"]["classes"])

    RISKY = {"guards-hooks", "dispatcher-worker", "concurrency-locks", "client-repo", "unknown"}

    def row_violations(self, job, row):
        d = QS.parents[1] / self.t["quality_receipts"]["path"]
        out = []
        if row.get("model") not in self.t["known_models"]:
            out.append("unknown model")
        if not (row.get("evidence") or "").strip():
            out.append("no evidence")
        if set(row.get("classes") or []) & self.RISKY:
            out.append("risky class")
        if "opus" not in str(row.get("model")) and not receipt_allows(job, "small-diff", row.get("model"), d):
            out.append("off Opus without a receipt")
        return out

    def test_every_small_diff_row_in_any_job_is_held_like_a_class_row(self):
        # PR #1055 review, major: the fleet guards iterate jobs[job].classes and never saw this row.
        for job, spec in self.t["jobs"].items():
            if spec.get("small_diff"):
                self.assertEqual(self.row_violations(job, spec["small_diff"]), [], job)
        bad = {"model": "claude-haiku-4-5", "classes": ["guards-hooks"], "evidence": "x"}
        self.assertEqual(self.row_violations("worker", bad), ["unknown model", "risky class", "off Opus without a receipt"])

    def test_small_diff_in_an_eligible_class_takes_the_row(self):
        self.t["jobs"]["review"]["small_diff"]["model"] = "claude-sonnet-5-5"
        self.assertEqual(model_route.size_route("review", "docs-text", self.DOC, self.t), "claude-sonnet-5-5")

    def test_negative_self_test_each_way_out_of_the_row(self):
        self.t["jobs"]["review"]["small_diff"]["model"] = "claude-sonnet-5-5"
        big = "+++ b/x\n" + "".join("+line %d\n" % i for i in range(31))
        for why, cls, diff in (("too many lines", "docs-text", big),
                               ("adds logic", "single-code-file", self.LOGIC),
                               ("risky class", "guards-hooks", self.DOC),
                               ("unknown class", "unknown", self.DOC),
                               ("empty diff", "docs-text", "")):
            self.assertIsNone(model_route.size_route("review", cls, diff, self.t), why)

    def test_the_row_is_opus_unless_a_receipt_holds(self):
        row = self.t["jobs"]["review"]["small_diff"]
        d = QS.parents[1] / self.t["quality_receipts"]["path"]
        self.assertTrue("opus" in row["model"] or receipt_allows("review", "small-diff", row["model"], d))
        self.assertFalse(set(row["classes"]) & {"guards-hooks", "dispatcher-worker", "concurrency-locks",
                                                "client-repo", "unknown"})

    def test_the_cli_reads_the_diff_and_names_the_class_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            files, diff = Path(tmp, "f"), Path(tmp, "d")
            files.write_text("docs/x.md\n")
            diff.write_text(self.DOC)
            r = subprocess.run([sys.executable, str(QS / "scripts" / "model_route.py"), "pick", "--job", "review", "--seat", "claude",
                                "--files-from", str(files), "--diff-from", str(diff)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("class=docs-text", r.stderr)
            self.assertEqual(r.stdout.strip(), self.t["jobs"]["review"]["small_diff"]["model"])



class ReviewFork(unittest.TestCase):
    """ASK-7844, founder 2026-12-22: "Does this need tools? Go to Opus. Does this not need
    tools? Go to Kimi or the other one." Decided from the changed files, in code."""

    # Kimi stands before Opus only while its test receipt passes the bar in the table (ASK-7844).
    KIMI = "bedrock:us.moonshotai.kimi-k3.1"
    TOOLS = ["codex:primary", "codex:secondary",
             *([KIMI] if model_route.seat_has_tools(KIMI, json.loads((QS / "model-routing.json").read_text())) else []),
             "claude:seat"]
    TEXT = ["bedrock:us.moonshotai.kimi-k3.1", "claude:seat"]

    def chain(self, names, diff=None):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "files"
            f.write_text("\n".join(names))
            args = ["--files-from", str(f)]
            if diff is not None:
                (Path(d) / "diff").write_text(diff)
                args += ["--diff-from", str(Path(d) / "diff")]
            env = {k: v for k, v in os.environ.items() if k != "KIPI_ROUTE_SEAT"}
            r = subprocess.run([sys.executable, str(QS / "scripts" / "model_route.py"), "pick", "--job", "review", *args],
                               capture_output=True, text=True, env=env)
        return r.stdout.split()

    def test_the_real_file_lists(self):
        # The kinds of files in PRs 1482, 1489 and 1535, all answered by Kimi on main.
        prd = [".prd-os/prds/prd-one-road-2026-12-23.md", ".prd-os/issues/road-08a-tools-fork.md"]
        self.assertEqual(self.chain(prd), self.TEXT)
        self.assertEqual(self.chain(prd + ["q-system/.q-system/model-routing.json"]), self.TOOLS)
        for path in ("a/run.py", "a/run.sh", "a/x.plist", "a/x.json", "Makefile", "a/x.zzz",
                     "a/tests/note.txt", "a/fixtures/pr-1482.txt", "a/test/x.md"):
            self.assertEqual(self.chain(prd + [path]), self.TOOLS, path)

    def test_no_list_needs_tools(self):
        self.assertEqual(self.chain([]), self.TOOLS)

    def test_a_rename_counts_both_names(self):
        self.assertEqual(self.chain(["new.md"], "diff --git a/old.py b/new.md\n"), self.TOOLS)
        self.assertEqual(self.chain(["a b.md"], "diff --git a/a b.md b/a b.md\n"), self.TEXT)
        self.assertEqual(self.chain(["n.md"], 'diff --git "a/\\303.md" "b/n.md"\n'), self.TOOLS)

    def test_a_seat_without_tools_never_walks_a_code_review(self):
        t = json.loads((QS / "model-routing.json").read_text())
        row = dict(t["routes"]["jobs"]["review"], chain=["bedrock:us.amazon.ergo-1.0", "new:seat", "claude:seat"])
        self.assertEqual(model_route.review_links(row, t, True), ["claude:seat"])

    def test_every_link_has_a_seat_row(self):
        t = json.loads((QS / "model-routing.json").read_text())
        review, seats = t["routes"]["jobs"]["review"], t["routes"]["seats"]
        for link in review["chain"] + review["text_chain"]:
            if seats[link]["tools"] != "receipt":
                self.assertIsInstance(seats[link]["tools"], bool, link)
                continue
            # A seat that has to pass a test: the bar is in the table, and no bar number may be missing.
            self.assertEqual(set(seats[link]["bar"]), {"min_true_majors", "min_refused_for_a_true_reason",
                                                       "min_usable", "max_false_majors"}, link)
            self.assertTrue(seats[link]["receipt"].endswith(".json"), link)
        self.assertIn(review["second_claude"], t["known_models"])
        self.assertIn("opus", review["second_claude"])

    def test_every_review_kind_is_read_by_opus_5_6_and_seconded_by_another_model(self):
        # ASK-3829 S1. The second read of a risky change is asked with --not-model <the first
        # reader>. One name for both is one model approving twice, which releases nothing.
        t = json.loads(TABLE.read_text())
        rows = {**t["jobs"]["review"]["classes"], "small_diff": t["jobs"]["review"]["small_diff"]}
        self.assertEqual({k: r["model"] for k, r in rows.items() if r["model"] != "claude-opus-5-6"}, {})
        for cls in t["jobs"]["review"]["classes"]:
            self.assertEqual(model_route.pick("review", cls), "claude-opus-5-6", cls)
        ask = [sys.executable, str(QS / "scripts" / "model_route.py"), "pick", "--job", "review", "--seat", "claude"]
        first = subprocess.run(ask, capture_output=True, text=True).stdout.strip()
        second = subprocess.run(ask + ["--not-model", first], capture_output=True, text=True).stdout.strip()
        self.assertEqual((first, second), ("claude-opus-5-6", "claude-opus-5-5"))

    def test_the_build_job_does_not_fork(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "files"
            f.write_text("docs/x.md")
            env = {k: v for k, v in os.environ.items() if k != "KIPI_ROUTE_SEAT"}
            r = subprocess.run([sys.executable, str(QS / "scripts" / "model_route.py"), "pick", "--job", "worker",
                                "--files-from", str(f)], capture_output=True, text=True, env=env)
        self.assertEqual(r.stdout.strip(), "bedrock:us.moonshotai.kimi-k3.1")


class ReviewTrial(unittest.TestCase):
    """ASK-3829 S5. Sonnet 5.6 reads normal changes while a marked trial row stands and its count of misses is live."""
    SONNET, REPO, NOW = "claude-sonnet-5-6", "assafkip/kipi-system", 1_800_000_000
    PLAIN = "q-system/x/plain.py"

    def setUp(self):
        self.t = json.loads(TABLE.read_text())
        self.row = self.t["jobs"]["review"]["trial"]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.count()

    def count(self, **change):
        (self.state / "review-trial.json").write_text(json.dumps(
            {"start": self.row["start"], "off": False, "counted_at": self.NOW - 3600, **change}))

    def ask(self, *files, diff=None, repo=REPO):
        diff = "".join(f"diff --git a/{f} b/{f}\n+x = 1\n" for f in files) if diff is None else diff
        return model_route.review_trial("review", list(files), repo, diff, self.t, set(), self.state, self.NOW)[0]

    def test_the_normal_kinds_are_read_by_sonnet(self):
        for files in ([self.PLAIN], [self.PLAIN, "b/y.sh"], ["q/tests/test_x.py"], ["a/b.json"], ["docs/x.md"]):
            self.assertEqual(self.ask(*files), self.SONNET, files)

    def test_no_whole_row_no_sonnet(self):
        for key in ("source", "start", "undo", "kinds", "repos", "max_misses", "window_merges", "max_count_age_days"):
            row = dict(self.row)
            row.pop(key)
            self.t["jobs"]["review"]["trial"] = row
            self.assertIsNone(self.ask(self.PLAIN), key)
        del self.t["jobs"]["review"]["trial"]
        self.assertIsNone(self.ask(self.PLAIN))

    def test_a_risky_or_unknown_change_is_refused_with_the_row(self):
        # A later edit of the row may not widen it either.
        self.row["kinds"] = [c["name"] for c in self.t["classes"]] + ["unknown"]
        for files in (["a/merge-gate.py"], ["q/linear-worker.sh"], ["a/lock.py"], ["a/pic.png"], [],
                      ["a/install-x.sh"], ["a/x.plist"], [self.PLAIN, "a/oauth.py"]):
            self.assertIsNone(self.ask(*files), files)
        for repo in ("client-path", "", "o/other"):
            self.assertIsNone(self.ask(self.PLAIN, repo=repo), repo)

    def test_the_diff_is_read_too(self):
        head = f"diff --git a/{self.PLAIN} b/{self.PLAIN}\n"
        for diff in ("", head + "+    fcntl.flock(fh)  # one writer, no race\n",
                     f"diff --git a/x/merge-gate.py b/{self.PLAIN}\n+x\n", head + 'diff --git "a/\\303.py" "b/\\303.py"\n'):
            self.assertIsNone(self.ask(self.PLAIN, diff=diff), diff)
        # Round two's diff: the file round one changed is not in it, so nobody knows what is in that.
        self.assertIsNone(self.ask(self.PLAIN, "b/y.py", diff=head + "+x = 1\n"))

    def test_no_live_count_no_sonnet(self):
        for change in ({"off": True}, {"off": None}, {"start": "2026-01-01"}, {"counted_at": self.NOW - 4 * 86400},
                       {"counted_at": self.NOW + 7200}, {"counted_at": None}):
            self.count(**change)
            self.assertIsNone(self.ask(self.PLAIN), change)
        for text in ("{cut", "[]"):
            (self.state / "review-trial.json").write_text(text)
            self.assertIsNone(self.ask(self.PLAIN), text)
        (self.state / "review-trial.json").unlink()
        self.assertIsNone(self.ask(self.PLAIN))

    def test_the_call_of_the_reviewer(self):
        def cli(name, *more):
            files, diff = self.state / "f", self.state / "d"
            files.write_text(name + "\n")
            diff.write_text(f"diff --git a/{name} b/{name}\n+x = 1\n")
            r = subprocess.run([sys.executable, str(SCRIPTS / "model_route.py"), "pick", "--job", "review", "--seat", "claude",
                                "--files-from", str(files), "--diff-from", str(diff), "--repo", self.REPO, *more],
                               capture_output=True, text=True, env={**os.environ, "KIPI_STATE_DIR": str(self.state)})
            return r.stdout.strip()
        self.count(counted_at=time.time())
        self.assertEqual(cli(self.PLAIN), self.SONNET)
        self.assertEqual(cli("a/merge-gate.py"), "claude-opus-5-6")
        # Two reads by one model are one read.
        self.assertIn("opus", cli(self.PLAIN, "--not-model", self.SONNET))


if __name__ == "__main__":
    unittest.main(verbosity=2)
