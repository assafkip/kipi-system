"""Ticket work routes off Claude on every path (RULE-2026-12-19-ROUTE, ASK-7393).

Founder, 2026-12-19: "that needs to be for every single path in the code." This pins:
  - the table: build seats are Ergo, review is Codex, Codex, then Opus, or Kimi on text only;
    writer jobs stay on Claude;
  - coverage: every agent launch site in this repo is classified in
    ticket-route-sites.json, and a BUILD or REVIEW site launches only through
    fleet-run.sh (the Claude seat through $FLEET_CLAUDE);
  - the door: what fleet-run.sh runs, and that Bedrock down is the hold marker alone.
Each coverage rule has a negative self-test on a seeded bad site, so a rule that can
never fire is caught here. The end-to-end proofs are scripts/test/test-worker-build-route.sh
and scripts/test/test-review-chain.sh. No live model, no live state: stubs and temp dirs.
"""
from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import pytest

QS = Path(__file__).resolve().parents[1]
ROOT = QS.parents[1]
SCRIPTS = QS / "scripts"
TABLE = QS / "model-routing.json"
SITES = QS / "ticket-route-sites.json"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(ROOT / "plugins" / "kipi-core"))
import model_route  # noqa: E402
from voiceloop import call_sites as cs  # noqa: E402

ERGO = "bedrock:us.amazon.ergo-1.0"
CHAIN = ["codex:primary", "codex:secondary", "bedrock:us.moonshotai.kimi-k3.1", "claude:seat"]
DOOR = "fleet-run.sh"


def cli(*args, env=None):
    e = dict(os.environ)
    e.pop("KIPI_ROUTE_SEAT", None)
    e.update(env or {})
    r = subprocess.run([sys.executable, str(SCRIPTS / "model_route.py"), *args],
                       capture_output=True, text=True, env=e)
    return r.stdout.strip()


def route_violations(root: Path, table: dict, sites: dict) -> list[str]:
    """Every way this repo's agent launches break the route. Empty means covered."""
    out = []
    found = cs.agent_sites(root)
    rows = sites.get("sites", {})
    for rel in sorted(set(found) - set(rows)):
        out.append(f"unclassified: {rel} launches {found[rel]}")
    for rel in sorted(set(rows) - set(found)):
        if (root / rel).exists():
            out.append(f"stale row: {rel} no longer launches an agent")
    routes = (table.get("routes") or {}).get("jobs") or {}
    for rel, row in sorted(rows.items()):
        if row.get("class") not in ("BUILD", "REVIEW") or rel not in found:
            continue
        raw = set(found[rel]) - {"claude"}
        if raw:
            out.append(f"bypass: {rel} ({row['class']}) launches {sorted(raw)} itself, not through {DOOR}")
        if DOOR not in (root / rel).read_text(errors="replace"):
            out.append(f"no door: {rel} ({row['class']}) never calls {DOOR}")
        for job in row.get("jobs") or []:
            if not routes.get(job):
                out.append(f"no route: {rel} job {job} has no routes.jobs row")
    return out


class Table(unittest.TestCase):
    def test_kimi_builds_first(self):
        # Founder 2026-12-26: "let kimi build like you suggested".
        self.assertEqual(cli("pick", "--job", "worker", "--issue", "ASK-1"), KIMI)

    def test_second_runner_is_codex_ergo_kimi_opus(self):
        # RULE-2026-11-06-C, founder 2026-12-24: every ticket works with Kimi and
        # Ergo, and Opus stays last.
        self.assertEqual(cli("pick", "--job", "second-runner").splitlines(),
                         ["codex:primary", "codex:secondary", "bedrock:us.amazon.ergo-1.0",
                          "bedrock:us.moonshotai.kimi-k3.1", "claude:seat"])

    def test_review_prints_the_chain_with_tools_in_order(self):
        self.assertEqual(cli("pick", "--job", "review").splitlines(), CHAIN)

    def test_claude_seat_is_a_claude_model(self):
        t = json.loads(TABLE.read_text())
        for job in ("worker", "review"):
            m = cli("pick", "--job", job, "--seat", "claude")
            self.assertIn(m, t["known_models"], job)
        self.assertIn(cli("pick", "--job", "worker", env={"KIPI_ROUTE_SEAT": "claude"}), t["known_models"])

    def test_writer_jobs_stay_on_claude(self):
        # dor-drafter, triage, alert-triage and route-decide read these rows (python pick).
        for job in ("dor-drafting", "fleet-triage", "alert-triage"):
            self.assertIn("claude", model_route.pick(job), job)
            self.assertIn("claude", cli("pick", "--job", job), job)
            self.assertIsNone(model_route.route(job), job)

    def test_door_reads_profile_and_logins_from_the_table(self):
        self.assertEqual(cli("bedrock").split(), ["kipi-test-run", "kipi-test-run"])
        row = json.loads(TABLE.read_text())["routes"]["bedrock"]
        self.assertEqual((row["profile"], row["region"]), ("ktlyst", "us-east-1"))
        self.assertTrue(cli("codex-home", "secondary").endswith(".codex-alt"))


class Coverage(unittest.TestCase):
    def test_every_site_in_this_repo_is_classified_and_routed(self):
        v = route_violations(ROOT, json.loads(TABLE.read_text()), json.loads(SITES.read_text()))
        self.assertEqual(v, [], "\n".join(v))

    def _repo(self, files: dict) -> Path:
        d = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(d)], check=True)
        for rel, text in files.items():
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text(text)
        subprocess.run(["git", "-C", str(d), "add", "-A"], check=True)
        return d

    def test_negative_self_test_each_rule_fires(self):
        table = json.loads(TABLE.read_text())
        d = self._repo({
            "build.sh": 'opencode run -m amazon-bedrock/x --auto "$P"\n',
            "review.sh": 'bash fleet-run.sh review --model codex:primary\ncodex exec -s read-only "$P"\n',
            "nodoor.sh": 'claude -p "$P" --model claude-opus-5\n',
            "new.sh": 'codex exec "$P"\n',
        })
        sites = {"sites": {
            "build.sh": {"class": "BUILD", "jobs": ["worker"]},
            "review.sh": {"class": "REVIEW", "jobs": ["review"]},
            "nodoor.sh": {"class": "BUILD", "jobs": ["no-such-job"]},
            "gone.sh": {"class": "WRITE"},
        }}
        (d / "gone.sh").write_text("echo nothing\n")
        v = route_violations(d, table, sites)
        joined = "\n".join(v)
        for want in ("unclassified: new.sh", "bypass: build.sh", "no door: build.sh",
                     "bypass: review.sh", "no door: nodoor.sh", "no route: nodoor.sh job no-such-job",
                     "stale row: gone.sh"):
            self.assertIn(want, joined)
        self.assertNotIn("no door: review.sh", joined)

    def test_detector_sees_each_non_claude_launch(self):
        self.assertEqual(cs.launch_kinds('opencode run -m x "$P"\n'), {"opencode"})
        self.assertEqual(cs.launch_kinds('"$CODEX" exec --model m\n'), {"codex"})
        self.assertEqual(cs.launch_kinds('aws bedrock-runtime converse --profile p\n'), {"bedrock"})
        self.assertEqual(cs.launch_kinds('args = ["opencode", "run", "--pure"]\n', True), {"opencode"})
        self.assertEqual(cs.launch_kinds('# opencode run in a comment\necho "codex exec"\n'), set())


class Door(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.env = dict(os.environ, HOME=str(self.tmp / "home"), KIPI_STATE_DIR=str(self.tmp / "state"))
        self.env.pop("KIPI_ROUTE_SEAT", None)
        oc = self.bin / "opencode"
        oc.write_text(f'#!/usr/bin/env bash\nprintf "%s\\n" "$@" > "{self.tmp}/oc.argv"\necho built\n')
        oc.chmod(0o755)
        self.env["KIPI_OPENCODE_BIN"] = str(oc)

    def door(self, *args, **extra):
        e = dict(self.env, **extra)
        return subprocess.run(["bash", str(SCRIPTS / DOOR), *args], capture_output=True, text=True, env=e)

    def test_build_runs_ergo_headless_in_the_tree(self):
        r = self.door("build", "--model", ERGO, "--dir", str(self.tmp), "--", "do it", KIPI_BEDROCK_PROBE="true")
        self.assertEqual(r.returncode, 0, r.stderr)
        argv = (self.tmp / "oc.argv").read_text().splitlines()
        self.assertEqual(argv[:6], ["run", "-m", "amazon-bedrock/us.amazon.ergo-1.0", "--auto", "--dir", str(self.tmp)])
        prompt = "\n".join(argv[6:])
        self.assertTrue(prompt.startswith("TEST BUDGET"), prompt[:200])
        self.assertTrue(prompt.endswith("do it"), prompt[-200:])

    def test_bedrock_down_is_the_hold_marker_alone(self):
        r = self.door("build", "--model", ERGO, "--dir", str(self.tmp), "--", "do it", KIPI_BEDROCK_PROBE="false")
        self.assertEqual(r.returncode, 75)
        self.assertEqual(r.stdout + r.stderr, "bedrock is unreachable\n")
        self.assertFalse((self.tmp / "oc.argv").exists(), "opencode ran although Bedrock was down")
        lib = SCRIPTS / "env-failure-lib.sh"
        held = subprocess.run(["bash", "-c", f'. "{lib}"; is_environmental "$1"', "_", r.stdout])
        self.assertEqual(held.returncode, 0, "the worker would charge this outage to the ticket")

    def scratch_door(self, tmpdir, root):
        """The box fleet-run.sh asks Codex for, as Codex gets it."""
        cx = self.tmp / "cx"
        cx.write_text(f'#!/usr/bin/env bash\nprintf "%s\\n" "$@" > "{self.tmp}/cx.argv"\n')
        cx.chmod(0o755)
        home = self.tmp / "home" / ".codex"
        home.mkdir(parents=True, exist_ok=True)
        (home / "auth.json").write_text("{}")   # a fake login in the temp HOME
        r = self.door("review", "--model", "codex:primary", "--root", str(root), "--codex-model", "m",
                      "--sandbox", "scratch", "--", "p", KIPI_CODEX_BIN=str(cx), TMPDIR=str(tmpdir))
        argv = (self.tmp / "cx.argv").read_text().splitlines() if (self.tmp / "cx.argv").exists() else []
        return r, argv

    # Its second half skips on Linux, so GitHub counts one test fewer than this Mac.
    @pytest.mark.mac_only
    def test_the_scratch_box_opens_one_folder(self):
        tree, scratch = self.tmp / "tree", self.tmp / "scratch"
        tree.mkdir()
        scratch.mkdir()
        r, argv = self.scratch_door(scratch, tree)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([a for a in argv if "write" in a],
                         [f'permissions.review.filesystem={{":root"="read","{scratch.resolve()}"="write"}}'])
        self.assertIn("permissions.review.network={enabled=false}", argv)
        self.assertIn('default_permissions="review"', argv)
        if not shutil.which("codex") or sys.platform != "darwin":
            self.skipTest("the box itself runs where codex is installed")
        # The real box, no model asked: one pytest file runs, a write into the checkout does not.
        (tree / "test_one.py").write_text("def test_one(tmp_path):\n    (tmp_path / 'f').write_text('x')\n")
        conf = [x for a in argv if a.startswith("permissions.") for x in ("-c", a)]
        box = subprocess.run(["codex", "sandbox", "-P", "review", *conf, "-C", str(tree), "bash", "-c",
                              f"'{sys.executable}' -m pytest -q -p no:cacheprovider test_one.py; touch in-checkout; "
                              "curl -sS -m 5 https://api.github.com >/dev/null 2>&1 && echo NETWORK"],
                             capture_output=True, text=True, timeout=90,
                             env=dict(os.environ, TMPDIR=str(scratch), PYTHONDONTWRITEBYTECODE="1"))
        self.assertIn("1 passed", box.stdout, box.stdout + box.stderr)
        self.assertFalse((tree / "in-checkout").exists(), "the box let a write into the checkout")
        self.assertNotIn("NETWORK", box.stdout)

    def test_a_temp_folder_that_holds_the_checkout_is_refused(self):
        tree = self.tmp / "tree"
        (tree / ".git").mkdir(parents=True)
        for tmpdir in (self.tmp, tree, tree / ".git", "/", self.tmp / "not-there"):
            r, argv = self.scratch_door(tmpdir, tree)
            self.assertEqual((r.returncode, argv), (2, []), (tmpdir, r.stdout + r.stderr))

    def test_codex_sandbox_reaches_codex_and_only_s_modes_pass(self):
        # PR #1278 CI: the door hard-coded "-s read-only", so the reviewer's
        # CODEX_SANDBOX stopped reaching codex. It is passed through now, and only
        # the two "-s <mode>" values pass, so the flag cannot smuggle in another option.
        cx = self.bin / "codex"
        cx.write_text(f'#!/usr/bin/env bash\nprintf "%s\\n" "$@" > "{self.tmp}/cx.argv"\necho ok\n')
        cx.chmod(0o755)
        home = self.tmp / "home" / ".codex"
        home.mkdir(parents=True)
        (home / "auth.json").write_text("{}")  # a fake login in the temp HOME, never a real one
        base = ("review", "--model", "codex:primary", "--root", str(self.tmp), "--codex-model", "m")
        r = self.door(*base, "--sandbox", "-s workspace-write", "--", "p", KIPI_CODEX_BIN=str(cx))
        self.assertEqual(r.returncode, 0, r.stderr)
        argv = (self.tmp / "cx.argv").read_text().splitlines()
        self.assertIn("workspace-write", argv)
        self.assertNotIn("read-only", argv)
        (self.tmp / "cx.argv").unlink()
        bad = self.door(*base, "--sandbox", "--dangerously-bypass-approvals-and-sandbox", "--", "p", KIPI_CODEX_BIN=str(cx))
        self.assertEqual(bad.returncode, 2)
        self.assertFalse((self.tmp / "cx.argv").exists(), "codex ran with a refused sandbox flag")

    def test_codex_login_absent_is_76_and_never_runs_codex(self):
        cx = self.bin / "codex"
        cx.write_text(f'#!/usr/bin/env bash\necho "$CODEX_HOME" > "{self.tmp}/cx.home"\necho ok\n')
        cx.chmod(0o755)
        r = self.door("review", "--model", "codex:secondary", "--root", str(self.tmp), "--codex-model", "m",
                      "--", "p", KIPI_CODEX_BIN=str(cx))
        self.assertEqual(r.returncode, 76)
        self.assertFalse((self.tmp / "cx.home").exists())
        alt = self.tmp / "home" / ".codex-alt"
        alt.mkdir(parents=True)
        (alt / "auth.json").write_text("")
        r = self.door("review", "--model", "codex:secondary", "--root", str(self.tmp), "--codex-model", "m",
                      "--", "p", KIPI_CODEX_BIN=str(cx))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.tmp / "cx.home").read_text().strip(), str(alt))

    def test_bedrock_review_returns_only_the_answer_text(self):
        aws = self.bin / "aws"
        body = {"output": {"message": {"content": [
            {"reasoningContent": {"reasoningText": {"text": "thinking"}}}, {"text": "VERDICT: APPROVE"}]}}}
        aws.write_text("#!/usr/bin/env bash\necho '" + json.dumps(body) + "'\n")
        aws.chmod(0o755)
        pf = self.tmp / "p.txt"
        pf.write_text("review this")
        files = self.tmp / "files"
        files.write_text("docs/plan.md\n")
        r = self.door("review", "--model", "bedrock:us.moonshotai.kimi-k3.1", "--prompt-file", str(pf),
                      "--files-from", str(files), KIPI_AWS_BIN=str(aws))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split("\n\n"), ["bedrock_review: us.moonshotai.kimi-k3.1 ran 0 commands, 0 tokens in "
                                                  "(0 from the cache), 0 out", "VERDICT: APPROVE\n"])

    def test_the_door_refuses_a_code_review_to_a_seat_without_tools_before_any_call(self):
        # ASK-7844: 425 reviews of 2026-12-21/22 went to a seat that cannot run anything.
        # Ergo's row has no tools. Kimi's own refusals are in test_kimi_box.py.
        calls = self.tmp / "aws.calls"
        aws = self.bin / "aws"
        aws.write_text(f"#!/usr/bin/env bash\necho call >> '{calls}'\nexit 1\n")
        aws.chmod(0o755)
        text, code = self.tmp / "text", self.tmp / "code"
        text.write_text("docs/plan.md\n")
        code.write_text("docs/plan.md\nautomation/x.conf\n")
        plain, with_diff = self.tmp / "p1", self.tmp / "p2"
        plain.write_text("review this change to the runner")
        with_diff.write_text("review\ndiff --git a/run.sh b/run.sh\n+x\n")
        merge, bare = self.tmp / "p3", self.tmp / "p4"
        merge.write_text("review\ndiff --cc run.sh\nindex 1,2..3\n")
        bare.write_text("review\n--- a/run.sh\n+++ b/run.sh\n@@ -1 +1 @@\n")
        ctx = self.tmp / "ctx"
        ctx.mkdir()
        (ctx / "pr.diff").write_text("diff --git a/old.py b/new.md\n")
        for name, prompt, extra, said in (
            ("no list at all", plain, [], "no file list: pass --files-from <file>"),
            ("a code file in the list", plain, ["--files-from", str(code)], "has no tools"),
            ("a text argument over a code diff in the prompt", with_diff, ["--files-from", str(text)], "has no tools"),
            ("a rename from code in pr.diff", plain, ["--files-from", str(text), "--context-dir", str(ctx)], "has no tools"),
            ("a merge diff in the prompt", merge, ["--files-from", str(text)], "has no tools"),
            ("a plain diff in the prompt", bare, ["--files-from", str(text)], "has no tools"),
            ("a list that cannot be read", plain, ["--files-from", str(self.tmp / "gone")], "cannot read"),
        ):
            with self.subTest(name):
                r = self.door("review", "--model", "bedrock:us.amazon.ergo-1.0", "--prompt-file",
                              str(prompt), *extra, KIPI_AWS_BIN=str(aws))
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn(said, r.stderr)
        self.assertFalse(calls.exists(), "Bedrock was called before the door refused")


class KimiNoToolsPrompt(unittest.TestCase):
    """ASK-7446: the review prompt is written for a reviewer with tools. Kimi on
    Converse has none, and on 2026-12-19 it answered PRs #1288, #1289 and chief
    #680 with one planning sentence and no review, so the chain fell to Opus."""

    def test_built_prompt_tells_kimi_it_cannot_run_anything_and_must_review_now(self):
        import bedrock_review
        ctx = Path(tempfile.mkdtemp())
        (ctx / "pr.diff").write_text("diff --git a/x b/x\n")
        text = bedrock_review.build_prompt("Run the tests, then review.", str(ctx))
        head = text[:text.index("Run the tests")]
        self.assertIn("cannot run commands", head)
        self.assertIn("Do not describe a plan", head)
        # PR #1291 round 1: review_is_usable needs the FINDINGS block, so the
        # preamble must not tell Kimi to stop at the VERDICT line.
        self.assertIn("last, the FINDINGS block", head)

    def test_prompt_with_no_context_still_carries_the_instruction(self):
        import bedrock_review
        text = bedrock_review.build_prompt("Review.", None)
        self.assertIn("cannot run commands", text)


KIMI = "bedrock:us.moonshotai.kimi-k3.1"
# The measured refusal of 2026-12-21: opencode exits 1 within seconds, one Error line,
# no edit (the Linear CreateFile tool schema that Bedrock refused for every Ergo build).
REFUSAL = "Error: The provided request is not valid"


class BuildFallbackChain(unittest.TestCase):
    """ASK-7844, founder 2026-12-21: a refused Ergo build moves to Kimi in the same
    run, with the reason in fleet-run.log; only every bedrock link refusing is the
    exit-75 hold. A link that edited the tree before failing never falls (PR #1411
    second seat, major). No live model: opencode is a stub that answers for Ergo, and
    aws is one for Kimi, which builds in the closed shell of bedrock_review.py."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fallback-chain-"))
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.tree = self.tmp / "tree"
        self.tree.mkdir()
        for argv in (["init", "-q"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                                      "--allow-empty", "-m", "base"]):
            subprocess.run(["git", "-C", str(self.tree), *argv], check=True, capture_output=True)
        self.state = self.tmp / "state"
        self.opencode = self.tmp / "opencode-stub"
        self.calls = self.tmp / "calls"

    def stub(self, ergo, kimi):
        """ergo / kimi: 'build', 'refuse', or 'edit-then-refuse'."""
        self.kimi_stub(kimi)
        def arm(kind):
            return {"build": 'echo "built on $m"; exit 0',
                    "refuse": f'echo "{REFUSAL}"; exit 1',
                    "edit-then-refuse": f'echo half > "{self.tree}/half.txt"; echo "Error: ThrottlingException: Too many requests"; exit 1',
                    }[kind]
        self.opencode.write_text(
            "#!/usr/bin/env bash\n"
            'm=""; while [ $# -gt 0 ]; do [ "$1" = "-m" ] && m="$2"; shift; done\n'
            f'echo "$m" >> "{self.calls}"\n'
            f'case "$m" in *ergo*) {arm(ergo)} ;; *) echo "no build of $m comes here"; exit 9 ;; esac\n'
            'exit 9\n')
        self.opencode.chmod(0o755)

    def kimi_stub(self, kind):
        """aws answers for Kimi, one file per turn; the sandbox stub answers the box's own
        probes as a closed one does, so this runs on Linux too."""
        turns = self.tmp / "turns"
        turns.mkdir(exist_ok=True)
        ask = {"stopReason": "tool_use", "output": {"message": {"role": "assistant", "content": [
            {"toolUse": {"toolUseId": "t1", "name": "bash", "input": {"command": "echo work > kimi.txt"}}}]}}}
        end = {"stopReason": "end_turn", "output": {"message": {"role": "assistant", "content": [
            {"text": "built on amazon-bedrock/us.moonshotai.kimi-k3.1"}]}}}
        for n, answer in enumerate({"build": [ask, end], "edit-then-refuse": [ask]}.get(kind, [])):
            (turns / str(n)).write_text(json.dumps(answer))
        aws, box = self.tmp / "aws", self.tmp / "sandbox"
        aws.write_text(
            "#!/usr/bin/env bash\n"
            f'n=$(cat "{turns}/n" 2>/dev/null || echo 0); echo $((n+1)) > "{turns}/n"\n'
            f'for a; do case "$a" in file://*) cp "${{a#file://}}" "{turns}/asked.$n" ;; esac; done\n'
            f'[ "$n" = 0 ] && echo amazon-bedrock/us.moonshotai.kimi-k3.1 >> "{self.calls}"\n'
            f'[ -f "{turns}/$n" ] || {{ echo "{REFUSAL}" >&2; exit 254; }}\n'
            f'cat "{turns}/$n"\n')
        box.write_text(
            '#!/usr/bin/env bash\nshift; for c; do :; done; c="${c#*$\'\\n\'}"\n'
            'case "$c" in "ls \\""*|"touch \\""*|"exec 3<>"*|"kill -0 "*) exit 1 ;; esac\nexec "$@"\n')
        for f in (aws, box):
            f.chmod(0o755)
        # Box.left() asks a library only a Mac has; here it answers "no program of this box".
        (self.tmp / "py").mkdir(exist_ok=True)
        (self.tmp / "py" / "sitecustomize.py").write_text(
            "import ctypes\nreal = ctypes.CDLL\nclass Lib:\n    def __init__(self):\n"
            "        self.sandbox_check = type('F', (), {'__call__': lambda s, *a: 1})()\n"
            "ctypes.CDLL = lambda n, *a, **k: Lib() if 'libsandbox' in str(n) else real(n, *a, **k)\n")

    def build(self, probe="true", model=ERGO, **more):
        env = dict(os.environ, HOME=str(self.tmp), KIPI_STATE_DIR=str(self.state),
                   KIPI_OPENCODE_BIN=str(self.opencode), KIPI_BEDROCK_PROBE=probe, TMPDIR=str(self.tmp),
                   KIPI_AWS_BIN=str(self.tmp / "aws"), KIPI_SANDBOX_BIN=str(self.tmp / "sandbox"),
                   PYTHONPATH=str(self.tmp / "py"))
        env.pop("KIPI_DISPATCHED_ISSUE", None)
        env.update(more)
        env.pop("KIPI_ROUTE_SEAT", None)
        env.pop("OPENCODE_CONFIG_CONTENT", None)
        return subprocess.run(["bash", str(SCRIPTS / DOOR), "build", "--model", model, "--dir", str(self.tree),
                               "--", "work the ticket"], capture_output=True, text=True, env=env, timeout=30)

    def falls(self):
        log = self.state / "fleet-run.log"
        return [l for l in log.read_text().splitlines() if "build fall:" in l] if log.exists() else []

    def models(self):
        return self.calls.read_text().split() if self.calls.exists() else []

    def test_the_table_names_ergo_then_the_claude_seat(self):
        r = subprocess.run([sys.executable, str(SCRIPTS / "model_route.py"), "fallback", "--job", "worker"],
                           capture_output=True, text=True)
        self.assertEqual(r.stdout.split(), [ERGO, "claude:seat"], r.stdout + r.stderr)

    def test_a_refused_kimi_build_runs_on_ergo_in_the_same_run(self):
        self.stub(ergo="build", kimi="refuse")
        r = self.build(model=KIMI)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.models()[-1], "amazon-bedrock/us.amazon.ergo-1.0")
        self.assertIn("fleet-run: built on " + ERGO, r.stdout)

    def test_each_finished_build_is_one_line_that_can_be_counted(self):
        for ergo, kimi, link, rc, edited in (("build", "build", KIMI, 0, 1), ("build", "refuse", ERGO, 0, 0),
                                             ("build", "edit-then-refuse", KIMI, 1, 1)):
            self.setUp()
            self.stub(ergo=ergo, kimi=kimi)
            self.build(model=KIMI)
            rows = [x for x in (self.state / "fleet-run.log").read_text().splitlines() if " seconds=" in x]
            self.assertEqual(len(rows), 1, rows)
            self.assertRegex(rows[0], rf"Z build model={link} seconds=\d+ rc={rc} edited={edited} ticket=")

    def test_the_finished_build_line_is_the_record_the_review_door_reads(self):
        """Both ends for real: Kimi builds, the lane commits under its own subject, Kimi is refused as reader."""
        self.stub(ergo="build", kimi="build")
        git = ["git", "-C", str(self.tree), "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.hooksPath=/dev/null"]
        subprocess.run([*git, "remote", "add", "origin", "https://example.invalid/o/some-repo.git"], check=True)
        subprocess.run([*git, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
        subprocess.run([*git, "checkout", "-q", "-b", "sana/ask-1"], check=True)
        self.assertEqual(self.build(model=KIMI).returncode, 0)
        self.assertRegex((self.state / "fleet-run.log").read_text(), r" repo=some-repo branch=sana/ask-1\n")
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "The counter reads both files (ASK-1)"], check=True)
        subprocess.run([*git, "checkout", "-q", "--detach"], check=True)   # a review tree has no branch
        (self.tmp / "files").write_text("a/b.py\n")
        r = subprocess.run([sys.executable, str(SCRIPTS / "model_route.py"), "review-door", "--model", KIMI, "--files-from",
                            str(self.tmp / "files"), "--root", str(self.tree), "--branch", "sana/ask-1"],
                           capture_output=True, text=True, env=dict(os.environ, KIPI_STATE_DIR=str(self.state)))
        self.assertIn("built this change", r.stdout + r.stderr)

    def test_a_refused_ergo_build_runs_on_kimi_in_the_same_run(self):
        self.stub(ergo="refuse", kimi="build")
        r = self.build()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.models(), ["amazon-bedrock/us.amazon.ergo-1.0", "amazon-bedrock/us.moonshotai.kimi-k3.1"])
        self.assertIn("fleet-run: built on " + KIMI, r.stdout)
        self.assertIn("built on amazon-bedrock/us.moonshotai.kimi-k3.1", r.stdout)
        self.assertEqual((self.tree / "kimi.txt").read_text(), "work\n", "Kimi's command did not reach the tree")
        self.assertNotIn(REFUSAL + "\n", r.stdout.replace("after: ", "\n"), "the refused link's output is not passed on")
        falls = self.falls()
        self.assertEqual(len(falls), 1, falls)
        self.assertIn("us.amazon.ergo-1.0 refused the build (rc=1: " + REFUSAL + ")", falls[0])

    def test_an_ergo_probe_failure_falls_to_kimi(self):
        self.stub(ergo="build", kimi="build")
        r = self.build(probe='case "$1" in *ergo*) exit 1 ;; esac; exit 0')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.models(), ["amazon-bedrock/us.moonshotai.kimi-k3.1"])
        self.assertIn("did not answer a probe", self.falls()[0])

    def test_every_link_refusing_is_the_hold(self):
        self.stub(ergo="refuse", kimi="refuse")
        r = self.build()
        self.assertEqual(r.returncode, 75, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "bedrock is unreachable\n", "the hold marker must be the whole output")
        self.assertEqual(len(self.falls()), 2, self.falls())

    def test_a_link_that_edited_the_tree_never_falls(self):
        self.stub(ergo="edit-then-refuse", kimi="build")
        r = self.build()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.models(), ["amazon-bedrock/us.amazon.ergo-1.0"])
        self.assertIn("ThrottlingException", r.stdout)
        self.assertEqual(self.falls(), [])
        self.assertTrue((self.tree / "half.txt").exists())

    def linear(self, issue):
        """A Linear on this machine that knows one answer."""
        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                body = json.dumps({"data": {"issue": issue}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return {"KIPI_LINEAR_API_URL": f"http://127.0.0.1:{srv.server_port}/graphql", "KIPI_LINEAR_API_KEY": "t",
                "KIPI_DISPATCHED_ISSUE": "ASK-9999"}

    def test_kimi_gets_the_text_of_the_ticket(self):
        # Its shell has no network; the worker's prompt only says where to read the ticket.
        self.stub(ergo="refuse", kimi="build")
        r = self.build(**self.linear({"identifier": "ASK-9999", "title": "T", "description": "OUTCOME_LINE_7844",
                                      "comments": {"nodes": []}}))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OUTCOME_LINE_7844", (self.tmp / "turns" / "asked.0").read_text())

    def test_no_text_of_the_ticket_is_no_build_by_kimi(self):
        self.stub(ergo="refuse", kimi="build")
        r = self.build(**self.linear(None))
        self.assertEqual(r.returncode, 75, r.stdout + r.stderr)
        self.assertFalse((self.tmp / "turns" / "asked.0").exists(), "Kimi was asked to build a ticket nobody could read")
        self.assertIn("ASK-9999 could not be read", self.falls()[1])

    def test_kimi_does_not_start_in_the_last_seconds_of_the_workers_clock(self):
        self.stub(ergo="refuse", kimi="build")
        r = self.build(KIPI_BUILD_SECONDS="90")
        self.assertEqual((r.returncode, r.stdout), (75, "bedrock is unreachable\n"), r.stderr)
        self.assertIn("and 0 commands", self.falls()[1])

    def test_a_box_that_does_not_hold_is_the_hold(self):
        self.stub(ergo="refuse", kimi="build")
        r = self.build(KIPI_SANDBOX_BIN="/usr/bin/false")
        self.assertEqual((r.returncode, r.stdout), (75, "bedrock is unreachable\n"), r.stderr)
        self.assertIn("no tools, so no build of code", self.falls()[1])

    def test_kimi_edits_and_then_no_answer_is_a_failed_build_not_the_hold(self):
        # 75 is the hold: the worker commits nothing after it, so the edits would be lost.
        self.stub(ergo="refuse", kimi="edit-then-refuse")
        r = self.build()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(REFUSAL, r.stdout)
        self.assertTrue((self.tree / "kimi.txt").exists())

    def test_an_edit_to_an_already_dirty_file_never_falls(self):
        # PR #1457 round 1, major: the path list did not change, the content did.
        for name in ("tracked.txt", "new.txt"):
            (self.tree / name).write_text("before\n")
        subprocess.run(["git", "-C", str(self.tree), "add", "tracked.txt"], check=True)
        subprocess.run(["git", "-C", str(self.tree), "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-q", "-m", "t"], check=True)
        (self.tree / "tracked.txt").write_text("dirty before the run\n")
        for name in ("tracked.txt", "new.txt"):
            self.calls.unlink(missing_ok=True)
            self.stub(ergo="refuse", kimi="build")
            self.opencode.write_text(self.opencode.read_text().replace(
                'echo "Error: The provided', f'echo again >> "{self.tree}/{name}"; echo "Error: The provided'))
            r = self.build()
            self.assertEqual(r.returncode, 1, (name, r.stdout + r.stderr))
            self.assertEqual(self.models(), ["amazon-bedrock/us.amazon.ergo-1.0"], name)

    def test_a_tree_that_is_not_git_never_falls(self):
        # Edits there cannot be seen, so a fall could hand the next link unrecorded work.
        subprocess.run(["mv", str(self.tree / ".git"), str(self.tmp / "git-moved")], check=True)
        self.stub(ergo="refuse", kimi="build")
        r = self.build()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.models(), ["amazon-bedrock/us.amazon.ergo-1.0"])

    def test_a_good_ergo_build_is_unchanged(self):
        self.stub(ergo="build", kimi="build")
        r = self.build()
        self.assertEqual((r.returncode, r.stdout), (0, "built on amazon-bedrock/us.amazon.ergo-1.0\n"), r.stderr)
        self.assertEqual(self.models(), ["amazon-bedrock/us.amazon.ergo-1.0"])
        self.assertEqual(self.falls(), [])

    def test_a_failure_that_is_not_a_refusal_never_falls(self):
        self.stub(ergo="build", kimi="build")
        self.opencode.write_text(f"#!/usr/bin/env bash\necho x >> \"{self.calls}\"\necho 'tests failed'\nexit 1\n")
        r = self.build()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.models(), ["x"])


class ReviewCommands(unittest.TestCase):
    """/issue-review and /prd-review name their reader by the code the PR reviewer uses."""

    def test_the_commands_walk_the_list_of_the_pr_reviewer(self):
        env = {k: v for k, v in os.environ.items() if k != "KIPI_ROUTE_SEAT"}
        agent = (SCRIPTS / "pr-review-agent.sh").read_text()
        walk = agent[agent.index("\nreview_chain() {"):]
        walk = f"SCRIPT_DIR='{SCRIPTS}'\n" + walk[:walk.index("\n}\n") + 3]
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("kipi-dsse/commands/issue-review.md", "prd-os/commands/prd-review.md"):
                text = (SCRIPTS.parents[2] / "plugins" / name).read_text()
                line = next(l.strip() for l in text.splitlines() if l.strip().startswith("python3 ") and " pick " in l)
                lists = {}
                for path in ("q-system/a.py", ".prd-os/prds/a.md"):
                    (Path(tmp) / "list").write_text(path + "\n")
                    e = dict(env, LIST=f"{tmp}/list")
                    said = subprocess.run(["bash", "-c", line], cwd=SCRIPTS.parents[2], env=e, capture_output=True, text=True)
                    want = subprocess.run(["bash", "-c", walk + 'review_chain --files-from "$LIST"'], env=e, capture_output=True, text=True)
                    lists[path] = said.stdout.split()
                    self.assertEqual(lists[path], want.stdout.split(), (name, path, said.stderr))
                self.assertNotEqual(*lists.values(), name)


class ErgoBuildBudget(unittest.TestCase):
    """ASK-7422: the build door carries the fixed test budget and a hard
    per-command shell timeout. No live model: opencode is a stub.

    Holds run-scoped-test-files-instead-of-the-full-suite: this prompt check is
    the door's hold against a build running the full suite."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.state = self.tmp / "state"
        self.opencode = self.tmp / "opencode-stub"

    def env(self, **extra):
        env = dict(
            os.environ,
            HOME=str(self.home),
            KIPI_STATE_DIR=str(self.state),
            KIPI_OPENCODE_BIN=str(self.opencode),
            KIPI_BEDROCK_PROBE="true",
        )
        env.pop("KIPI_ROUTE_SEAT", None)
        env.pop("OPENCODE_CONFIG_CONTENT", None)
        env.update(extra)
        return env

    def build(self, timeout=10, **extra):
        return subprocess.run(
            ["bash", str(SCRIPTS / DOOR), "build", "--model", ERGO,
             "--dir", str(self.tmp), "--", "work the ticket"],
            capture_output=True, text=True, env=self.env(**extra), timeout=timeout,
        )

    def write_stub(self, body):
        self.opencode.write_text("#!/usr/bin/env bash\n" + body)
        self.opencode.chmod(0o755)

    def test_build_prompt_carries_the_fixed_test_budget(self):
        self.write_stub(
            f'printf "%s\\n" "$@" > "{self.tmp}/argv"\n'
            'for last do :; done\n'
            f'printf "%s" "$last" > "{self.tmp}/prompt"\n'
            f'printf "%s" "${{OPENCODE_CONFIG_CONTENT:-}}" > "{self.tmp}/config"\n'
            f'printf "%s" "${{KIPI_FLEET_SHELL_TIMEOUT:-}}" > "{self.tmp}/timeout"\n'
            'echo built\n'
        )
        r = self.build()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        prompt = (self.tmp / "prompt").read_text()
        self.assertTrue(prompt.startswith("TEST BUDGET"), prompt[:300])
        self.assertIn("one mutant per new decision point", prompt)
        self.assertIn("No main suite", prompt)
        self.assertIn("at most one neighbouring test file", prompt)
        self.assertEqual((self.tmp / "timeout").read_text(), "120")
        config = json.loads((self.tmp / "config").read_text())
        self.assertTrue(Path(config["shell"]).is_file(), config)

    def test_build_config_turns_linear_mcp_tools_off(self):
        # ASK-7844: Linear's MCP added CreateFile (content maxLength 69905068) on
        # 2026-12-21; Bedrock Ergo refuses any tool schema with maxLength >= 10M,
        # so every build failed in seconds. Builds use `kipi linear` over bash.
        self.write_stub(
            f'printf "%s" "${{OPENCODE_CONFIG_CONTENT:-}}" > "{self.tmp}/config"\n'
            'echo built\n'
        )
        r = self.build(OPENCODE_CONFIG_CONTENT='{"tools":{"keep_me":false}}')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        config = json.loads((self.tmp / "config").read_text())
        self.assertIs(config["tools"].get("linear_*"), False, config)
        self.assertIs(config["tools"].get("keep_me"), False, config)
        self.assertTrue(Path(config["shell"]).is_file(), config)
        # The worker sets no prior config: the key must be created, not only merged.
        r = self.build()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        config = json.loads((self.tmp / "config").read_text())
        self.assertEqual(config["tools"], {"linear_*": False, "miyo_*": False}, config)

    def test_wrapper_runs_zsh_and_bash_as_a_login_shell(self):
        # PR #1286 review, major: a non-login zsh never reads the profile, so
        # /opt/homebrew/bin (codex, kipi) drops off PATH in unattended builds.
        self.write_stub(
            f'printf "%s" "${{OPENCODE_CONFIG_CONTENT:-}}" > "{self.tmp}/config"\n'
            'echo built\n'
        )
        r = self.build()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        wrapper = json.loads((self.tmp / "config").read_text())["shell"]
        fake = self.tmp / "bash"
        fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{self.tmp}/shell-argv"\n')
        fake.chmod(0o755)
        for passed in (["-c", "true"], ["-l", "-c", "true"]):
            env = dict(os.environ, KIPI_FLEET_REAL_SHELL=str(fake), KIPI_FLEET_SHELL_TIMEOUT="5")
            run = subprocess.run([wrapper, *passed], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            got = (self.tmp / "shell-argv").read_text().split("\n")
            self.assertEqual(got.count("-l"), 1, (passed, got))
            self.assertEqual(got[got.index("-c") + 1], "true", got)

    def test_hung_tool_command_is_killed_at_the_cap_and_named(self):
        self.write_stub(
            'shell="$(python3 -c \'import json,os; '
            'print(json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT", "{}")).get("shell", ""))\')"\n'
            'if [ -z "$shell" ]; then\n'
            '  sleep 600\n'
            '  exit $?\n'
            'fi\n'
            '"$shell" -c "sleep 600"\n'
            'rc=$?\n'
            'echo "stub tool command exited $rc"\n'
            'exit "$rc"\n'
        )
        started = time.monotonic()
        r = self.build(timeout=8, KIPI_FLEET_SHELL_TIMEOUT="2")
        elapsed = time.monotonic() - started
        out = r.stdout + r.stderr
        self.assertLess(elapsed, 7, out)
        self.assertEqual(r.returncode, 124, out)
        self.assertIn("HANG KILLED", out)
        self.assertIn("sleep 600", out)
        self.assertIn("2s", out)


if __name__ == "__main__":
    unittest.main()
