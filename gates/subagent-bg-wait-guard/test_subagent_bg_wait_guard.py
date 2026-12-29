#!/usr/bin/env python3
"""The background wait guard holds an agent for its own running work and for nobody else's.

The guard runs as Claude Code runs it: the event as JSON on stdin, a transcript on disk.
Event and result shapes are copied from real SubagentStop events of 2026-12-24 (one agent
with a Monitor and one background command). State and logs go to a temp folder, never the
live ones. kipi-update.sh runs the Guard class before it installs the guard, so this file
needs only the standard library.

Run: python3 gates/subagent-bg-wait-guard/test_subagent_bg_wait_guard.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

GUARD = Path(os.environ.get("SBWG_UNDER_TEST") or Path(__file__).with_name("subagent_bg_wait_guard.py"))
ME = "a1111111111111111"
# The jobs of nine other agents that one agent was refused for, three times, on 2026-12-24.
OTHERS = ("b3b3ncuv7 bc7cvo5um bpzvow9ql bop6crn38 bbi1dv412 b8usej41r b6ek71um5 bnp8vsmq7 "
          "b81ynd4x5 b60vssoor bj2lz33yn b8jm53ah5 bo4dhbmqt bizzfro6t bsprw1ula b2vivqet1").split()
STARTED = {
    "shell": "Command running in background with ID: %s. Output is being written to: /private/tmp/x/tasks/%s.output.",
    "moved": "Command did not complete within its 4s timeout and was moved to the background (ID: %s). "
             "Output is being written to: /private/tmp/x/tasks/%s.output.",
    "monitor": "Monitor started (task %s, expires in 1m 10s unless the source ends first). %.0s",
}


def call(n, text, name="Bash", **inp):
    """One tool call and its result, as an agent's transcript stores them."""
    tid = "toolu_%04d" % n
    return [{"agentId": ME, "type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": tid, "name": name, "input": inp}]}},
            {"agentId": ME, "type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": tid, "content": text}]}}]


def started(n, task_id, command, how="shell"):
    return call(n, STARTED[how] % (task_id, task_id), "Monitor" if how == "monitor" else "Bash", command=command)


def task(task_id, command=None, kind="shell", status="running"):
    t = {"id": task_id, "type": kind, "status": status, "description": "bg"}
    return t if command is None else dict(t, command=command)


class Stop(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sbwg-")
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def stop(self, records, tasks, **over):
        path = self.dir / "agent.jsonl"
        if records is not None:
            path.write_text("".join(json.dumps(r) + "\n" for r in records))
        event = {"session_id": "s1", "hook_event_name": "SubagentStop", "agent_id": ME,
                 "agent_type": "general-purpose", "agent_transcript_path": str(path),
                 "background_tasks": [task(ME, kind="subagent")] + tasks, **over}
        r = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(event), capture_output=True, text=True,
                           timeout=30, env=dict(os.environ, SBWG_LOG_DIR=str(self.dir / "logs"),
                                                SBWG_STATE_DIR=str(self.dir / "state")))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["reason"] if r.stdout.strip() else None


class Guard(Stop):
    def test_sixteen_jobs_of_other_agents_in_a_printed_log_do_not_hold_it(self):
        log = "\n".join('{"event": "block", "owned_blocking": ["%s"]}' % i for i in OTHERS)
        self.assertIsNone(self.stop(call(1, log, command="tail -40 logs/guard.jsonl"),
                                    [task(i, "bash review.sh %s" % i) for i in OTHERS]))

    def test_a_printed_start_sentence_of_another_agent_does_not_hold_it(self):
        self.assertIsNone(self.stop(call(1, STARTED["shell"] % ("b3b3ncuv7", "b3b3ncuv7"), command="cat other.log"),
                                    [task("b3b3ncuv7", "sleep 90")]))

    def test_two_calls_in_one_message_are_not_mixed_up(self):
        (ask1, said1), (ask2, said2) = call(1, "b3b3ncuv7", command="cat other.log"), started(2, "b9fjkjgx7", "sleep 90")
        for one, two in ((ask1, ask2), (said1, said2)):
            one["message"]["content"] += two["message"]["content"]
        said = self.stop([ask1, said1], [task("b3b3ncuv7", "sleep 90"), task("b9fjkjgx7", "sleep 90")])
        self.assertIn("b9fjkjgx7", said or "")
        self.assertNotIn("b3b3ncuv7", said)

    def test_its_own_job_holds_it_in_every_form(self):
        long = "echo " + "x" * 1200
        for how, typed, listed, kind in (("shell", "sleep 61; echo done", None, "shell"),
                                         ("moved", "sleep 90", None, "shell"),
                                         ("shell", long, long[:1000] + "\u2026 [+205 chars]", "shell"),
                                         ("monitor", "for i in 1 2; do sleep 10; done", None, "monitor")):
            for status in ("running", "pending"):
                with self.subTest(how=how, kind=kind, status=status):
                    said = self.stop(started(1, "b9fjkjgx7", typed, how), [task("b9fjkjgx7", listed or typed, kind, status)],
                                     agent_id="a%s%s%d" % (how, status, len(typed)))
                    self.assertIn("b9fjkjgx7", said or "")

    def test_its_own_job_holds_it_among_the_jobs_of_others(self):
        records = call(1, " ".join(OTHERS + ["b9fjkjgx7"]), command="cat guard.jsonl") + started(2, "b9fjkjgx7", "sleep 90")
        said = self.stop(records, [task(i, "sleep 90") for i in OTHERS] + [task("b9fjkjgx7", "sleep 90")])
        self.assertIn("b9fjkjgx7", said or "")
        self.assertIn("tasks/b9fjkjgx7.output", said)
        self.assertFalse([i for i in OTHERS if i in said])

    def test_a_listed_task_without_a_command_is_still_held_by_its_id(self):
        self.assertIn("b9fjkjgx7", self.stop(call(1, "started b9fjkjgx7", "Other"),
                                             [task("b9fjkjgx7", kind="workflow")]) or "")

    def test_an_ended_job_or_a_child_agent_does_not_hold_it(self):
        records = started(1, "b9fjkjgx7", "sleep 90") + call(2, "agent achild00 launched", "Agent")
        self.assertIsNone(self.stop(records, [task("b9fjkjgx7", "sleep 90", status="completed"),
                                              task("achild00", kind="subagent")]))

    def test_three_refusals_then_it_may_stop_and_an_alert_is_logged(self):
        records, tasks = started(1, "b9fjkjgx7", "sleep 90"), [task("b9fjkjgx7", "sleep 90")]
        self.assertEqual([bool(self.stop(records, tasks)) for _ in range(4)], [True, True, True, False])
        self.assertEqual(len((self.dir / "logs" / "alerts.jsonl").read_text().splitlines()), 1)

    def test_what_it_cannot_read_never_holds_an_agent(self):
        job = [task("b9fjkjgx7", "sleep 90")]
        self.assertIsNone(self.stop(None, job))
        self.assertIsNone(self.stop([], job))
        self.assertIsNone(self.stop([5, {"message": "b9fjkjgx7"}, {"message": {"content": "b9fjkjgx7"}}], job))
        self.assertIsNone(self.stop(started(1, "b9fjkjgx7", "sleep 90"), job, hook_event_name="Stop"))


class Speed(Stop):
    """Apart from Guard, so a loaded machine cannot stop an install."""

    def test_a_64_mb_transcript_is_read_well_inside_the_10_second_limit(self):
        path = self.dir / "agent.jsonl"
        pad = json.dumps({"agentId": ME, "type": "assistant", "pad": "x" * 1000}) + "\n"
        with open(path, "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in started(1, "b9fjkjgx7", "sleep 90")))
            f.write(pad * (64 * 1024))
            f.write("".join(json.dumps(r) + "\n" for r in call(2, " ".join(OTHERS), command="cat guard.jsonl")))
        t0 = time.time()
        said = self.stop(None, [task(i, "sleep 90") for i in OTHERS] + [task("b9fjkjgx7", "sleep 90")])
        self.assertIn("b9fjkjgx7", said or "")
        self.assertLess(time.time() - t0, 8)


class Install(unittest.TestCase):
    """kipi-update.sh install_wait_guard, run on its own against a home folder in a temp dir."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="sbwg-home-")
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.src = Path(self.tmp.name) / "skel/gates/subagent-bg-wait-guard"
        self.src.mkdir(parents=True)
        self.dst = self.home / ".config/kipi/subagent-bg-wait-guard/hooks/subagent_bg_wait_guard.py"
        (self.src / GUARD.name).write_text("# reviewed\n")
        self.sent = Path(self.tmp.name) / "alerts"
        self.notify = Path(self.tmp.name) / "notify.sh"
        self.notify.write_text('printf "%%s\\n" "$*" >> "%s"\n' % self.sent)

    def install(self, tests_pass=True):
        (self.src / ("test_" + GUARD.name)).write_text("raise SystemExit(%d)\n" % (not tests_pass))
        text = (Path(__file__).resolve().parents[2] / "kipi-update.sh").read_text()
        body = text[text.index('WAIT_GUARD_NOT_INSTALLED=""\ninstall_wait_guard() {'):]
        body = body[:body.index("\n}\n") + 3]
        r = subprocess.run(["bash", "-c", "set -euo pipefail\n" + body + "install_wait_guard\n"
                            'echo "summary:$WAIT_GUARD_NOT_INSTALLED"'], capture_output=True,
                           text=True, env=dict(os.environ, HOME=str(self.home), SCRIPT_DIR=str(self.src.parents[1]),
                                          KIPI_NOTIFY=str(self.notify)))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout + r.stderr

    def test_it_replaces_the_installed_copy_and_keeps_the_old_one(self):
        self.dst.parent.mkdir(parents=True)
        self.dst.write_text("# old\n")
        self.assertIn("installed the reviewed copy", self.install())
        self.assertIn("--recovered kipi-update", self.sent.read_text())
        self.assertEqual(self.dst.read_text(), "# reviewed\n")
        self.assertEqual(Path(str(self.dst) + ".previous").read_text(), "# old\n")
        self.assertIn("is the reviewed one", self.install())
        self.assertEqual(Path(str(self.dst) + ".previous").read_text(), "# old\n")

    def test_a_guard_that_fails_its_tests_is_not_installed(self):
        self.dst.parent.mkdir(parents=True)
        self.dst.write_text("# old\n")
        self.assertIn("summary:its tests fail here", self.install(tests_pass=False))
        self.assertEqual(self.dst.read_text(), "# old\n")
        self.assertIn("guard is not installed", self.sent.read_text())

    def test_a_copy_that_does_not_land_is_reported(self):
        self.dst.parent.mkdir(parents=True)
        self.dst.write_text("# old\n")
        self.dst.parent.chmod(0o555)
        self.addCleanup(self.dst.parent.chmod, 0o755)
        self.assertIn("summary:the copy did not land", self.install())
        self.assertIn("guard is not installed", self.sent.read_text())

    def test_a_machine_without_the_guard_gets_nothing(self):
        self.assertEqual(self.install(), "summary:\n")
        self.assertFalse(self.sent.exists())
        self.assertFalse(self.home.exists())


if __name__ == "__main__":
    unittest.main()
