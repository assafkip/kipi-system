#!/usr/bin/env python3
"""Kimi reviews code with a shell, in a closed box, once its test receipt passes (ASK-7844).

No live model and no paid call: `_turn` or KIPI_AWS_BIN is a stand-in. The box itself is
macOS only (sandbox-exec), so RealBox runs on the Mac; everywhere else the case that counts
is OpenBox: a box that does not hold gives no review.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

QS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(QS / "scripts"))
import bedrock_review  # noqa: E402
import model_route  # noqa: E402

KIMI = "bedrock:us.moonshotai.kimi-k3.1"


def git_tree(path, *subjects):
    path.mkdir()
    git = ["git", "-C", str(path), "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.hooksPath=/dev/null"]
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "base"], check=True)
    subprocess.run([*git, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
    for s in subjects:
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", s], check=True)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="kimi-box-test-")
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name).resolve()


class Receipt(Base):
    """The switch is the test's receipt. The counts are added up from its rows."""

    def seat(self, rows, link=KIMI):
        f = self.tmp / "receipt.json"
        f.write_text(json.dumps({"seat": link, "reviews": rows}))
        row = {"tools": "receipt", "receipt": str(f),
               "bar": {"min_true_majors": 3, "min_refused_for_a_true_reason": 2, "min_usable": 3, "max_false_majors": 1}}
        return model_route.seat_has_tools(KIMI, {"routes": {"seats": {KIMI: row}}})

    def rows(self, **change):
        rows = [{"pr": n, "verdict": "REQUEST CHANGES", "usable": True, "true_majors": 1, "false_majors": 0} for n in (1, 2, 3)]
        rows[0].update(change)
        return rows

    def test_at_the_bar_it_is_a_seat(self):
        self.assertTrue(self.seat(self.rows(false_majors=1)))

    def test_one_under_or_over_the_bar_is_not(self):
        for change in ({"true_majors": 0}, {"false_majors": 2}, {"usable": False}):
            self.assertFalse(self.seat(self.rows(**change)), change)
        two = [dict(r, verdict="APPROVE") for r in self.rows()[:2]] + self.rows()[2:]
        self.assertFalse(self.seat(two), "approved, so not refused for a true reason")

    def test_the_same_review_twice_counts_once(self):
        self.assertFalse(self.seat([self.rows()[0]] * 3))

    def test_no_receipt_or_one_for_another_seat_is_no_seat(self):
        self.assertFalse(self.seat(self.rows(), link="bedrock:other"))
        self.assertFalse(self.seat([{"pr": 1}]))
        row = {"tools": "receipt", "receipt": str(self.tmp / "absent.json"), "bar": {}}
        self.assertFalse(model_route.seat_has_tools(KIMI, {"routes": {"seats": {KIMI: row}}}))


class Door(Base):
    """review_door for a seat with tools."""

    def setUp(self):
        super().setUp()
        self.files = self.tmp / "files"
        self.files.write_text("a/b.py\n")
        keep = model_route.seat_has_tools
        self.addCleanup(setattr, model_route, "seat_has_tools", keep)
        model_route.seat_has_tools = lambda link, table: link == KIMI

    def door(self, root):
        return model_route.review_door(KIMI, str(self.files), [], str(root))

    def test_code_with_a_tree_is_let_in(self):
        self.assertEqual(self.door(git_tree(self.tmp / "t", "Ergo build edits, committed by the worker")), "")

    def test_what_kimi_built_it_does_not_review(self):
        why = self.door(git_tree(self.tmp / "t", "Kimi build edits, committed by the worker (ASK-1)", "a later fix"))
        self.assertIn("built this change", why)

    def test_code_with_no_tree_is_refused(self):
        self.assertIn("needs --root", self.door(""))

    def test_a_tree_whose_log_cannot_be_read_is_refused(self):
        with self.assertRaises(RuntimeError):   # the review-door verb turns this into a refusal
            self.door(self.tmp)


class OpenBox(Base):
    """A box that does not hold: exit 75, and the model is never asked."""

    def test_no_review_and_no_call(self):
        calls, aws, box = self.tmp / "calls", self.tmp / "aws", self.tmp / "open-box"
        aws.write_text(f"#!/usr/bin/env bash\necho call >> '{calls}'\nexit 1\n")
        box.write_text('#!/usr/bin/env bash\nshift 2\nexec "$@"\n')   # drops the profile
        for f in (aws, box):
            f.chmod(0o755)
        prompt = self.tmp / "p"
        prompt.write_text("review")
        home = self.tmp / "home"   # the probe that writes to the home folder must find this one
        home.mkdir()
        r = subprocess.run([sys.executable, str(QS / "scripts" / "bedrock_review.py"), "review", "--model", "m",
                            "--prompt-file", str(prompt), "--tree", str(git_tree(self.tmp / "t"))],
                           capture_output=True, text=True,
                           env={**os.environ, "HOME": str(home), "KIPI_AWS_BIN": str(aws), "KIPI_SANDBOX_BIN": str(box)})
        self.assertEqual(r.returncode, 75, r.stdout + r.stderr)
        self.assertIn("no tools, so no review of code", r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertFalse(calls.exists(), "the model was asked although the box is open")


class FakeBox:
    tree = "/t"

    def __init__(self):
        self.ran = []

    def run(self, cmd, seconds=0):
        self.ran.append(cmd)
        return 0, "out of " + cmd


def ask(*cmds):
    return {"stopReason": "tool_use", "output": {"message": {"role": "assistant", "content": [
        {"toolUse": {"toolUseId": c, "name": "bash", "input": {"command": c}}} for c in cmds]}}}


class Loop(Base):
    def play(self, answers):
        sent = []
        keep = bedrock_review._turn
        self.addCleanup(setattr, bedrock_review, "_turn", keep)
        bedrock_review._turn = lambda req, timeout: (sent.append(json.loads(json.dumps(req))), answers[min(len(sent), len(answers)) - 1])[1]
        return sent

    def test_commands_run_and_their_output_goes_back(self):
        end = {"stopReason": "end_turn", "output": {"message": {"role": "assistant", "content": [{"text": "VERDICT: APPROVE"}]}}}
        sent, box = self.play([ask("ls", "pytest"), end]), FakeBox()
        self.assertEqual(bedrock_review.review_with_tools("m", "review", box), ("VERDICT: APPROVE", 2))
        self.assertEqual(box.ran, ["ls", "pytest"])
        back = sent[1]["messages"][-1]["content"]
        self.assertEqual([b["toolResult"]["toolUseId"] for b in back if "toolResult" in b], ["ls", "pytest"])
        self.assertIn("out of pytest", back[1]["toolResult"]["content"][0]["text"])

    def test_a_model_that_never_answers_ends_at_the_turn_cap(self):
        self.play([ask("ls")])
        box = FakeBox()
        with self.assertRaises(RuntimeError):
            bedrock_review.review_with_tools("m", "review", box)
        self.assertEqual(len(box.ran), bedrock_review.MAX_TURNS)

    def test_the_count_it_prints_is_the_count_the_gate_reads(self):
        f = self.tmp / "r.md"
        for n in (0, 31):
            f.write_text(f"bedrock_review: us.moonshotai.kimi-k3.1 ran {n} commands\n\nreview\n")
            r = subprocess.run([sys.executable, str(QS / "scripts" / "review-tier.py"), "--seat-commands", str(f)],
                               capture_output=True, text=True)
            self.assertEqual(r.stdout.strip(), str(n), r.stderr)


@unittest.skipUnless(sys.platform == "darwin", "sandbox-exec is macOS only; OpenBox covers the refusal")
class RealBox(Base):
    def box(self):
        tmp = self.tmp / "box"
        tmp.mkdir()
        return bedrock_review.Box(str(git_tree(self.tmp / "t")), "", str(tmp))

    def test_it_holds_and_it_works(self):
        box = self.box()
        self.assertEqual(box.holds(), "")
        rc, out = box.run("echo x > here && cat here && git log -1 --format=%s && python3 -c 'print(6*7)'")
        self.assertEqual((rc, out.split()), (0, ["x", "base", "42"]))
        self.assertNotIn("AWS", box.run("env")[1])

    def test_a_command_ends_at_its_limit_and_leaves_no_child(self):
        rc, out = self.box().run("sleep 60 & echo $!; sleep 60", seconds=2)
        self.assertEqual(rc, 124, out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
