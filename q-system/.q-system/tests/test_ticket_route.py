"""Ticket work routes off Claude on every path (RULE-2026-12-19-ROUTE, ASK-7393).

Founder, 2026-12-19: "that needs to be for every single path in the code." This pins:
  - the table: build seats are Ergo, review is Codex, Codex, Kimi, then the Claude seat;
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

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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
    def test_build_seats_are_ergo(self):
        self.assertEqual(cli("pick", "--job", "worker", "--issue", "ASK-1"), ERGO)
        self.assertEqual(cli("pick", "--job", "second-runner"), ERGO)

    def test_review_prints_the_four_step_chain_in_order(self):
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
        self.assertEqual(cli("bedrock").split(), ["ktlyst", "us-east-1"])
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
        self.assertEqual(argv, ["run", "-m", "amazon-bedrock/us.amazon.ergo-1.0", "--auto", "--dir", str(self.tmp), "do it"])

    def test_bedrock_down_is_the_hold_marker_alone(self):
        r = self.door("build", "--model", ERGO, "--dir", str(self.tmp), "--", "do it", KIPI_BEDROCK_PROBE="false")
        self.assertEqual(r.returncode, 75)
        self.assertEqual(r.stdout + r.stderr, "bedrock is unreachable\n")
        self.assertFalse((self.tmp / "oc.argv").exists(), "opencode ran although Bedrock was down")
        lib = SCRIPTS / "env-failure-lib.sh"
        held = subprocess.run(["bash", "-c", f'. "{lib}"; is_environmental "$1"', "_", r.stdout])
        self.assertEqual(held.returncode, 0, "the worker would charge this outage to the ticket")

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
        r = self.door("review", "--model", "bedrock:us.moonshotai.kimi-k3.1", "--prompt-file", str(pf),
                      KIPI_AWS_BIN=str(aws))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "VERDICT: APPROVE")


if __name__ == "__main__":
    unittest.main()
