#!/usr/bin/env python3
"""Kimi reviews code with a shell, in a closed box, once its test receipt passes (ASK-7844).

No live model and no paid call: `_turn` or KIPI_AWS_BIN is a stand-in. The box itself is
macOS only (sandbox-exec), so RealBox runs on the Mac; everywhere else the case that counts
is OpenBox: a box that does not hold gives no review.
"""
import ctypes
import json
import os
import pty
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import pytest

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
        env = mock.patch.dict(os.environ, KIPI_STATE_DIR=str(self.tmp / "state"))   # never the live build log
        env.start()
        self.addCleanup(env.stop)

    def door(self, root, branch=""):
        return model_route.review_door(KIMI, str(self.files), [], str(root), *([branch] if branch else []))

    def test_code_with_a_tree_is_let_in(self):
        self.assertEqual(self.door(git_tree(self.tmp / "t", "Ergo build edits, committed by the worker")), ("", True))

    def test_text_is_let_in_without_a_shell(self):
        self.files.write_text("docs/a.md\n")
        self.assertEqual(self.door(git_tree(self.tmp / "t")), ("", False))

    def test_what_kimi_built_it_does_not_review(self):
        why = self.door(git_tree(self.tmp / "t", "Kimi build edits, committed by the worker (ASK-1)", "a later fix"))
        self.assertIn("built this change", why[0])

    def test_text_that_kimi_built_it_does_not_review_either(self):
        self.files.write_text("docs/a.md\n")
        why = self.door(git_tree(self.tmp / "t", "Kimi build edits, committed by the worker (ASK-1)"))
        self.assertIn("built this change", why[0])

    def test_a_repo_on_master_or_with_no_remote_is_asked_the_same(self):
        for ref in ("refs/remotes/origin/master", "refs/remotes/origin/HEAD", ""):
            for n, (subject, shell) in enumerate((("Ergo build edits, committed", True), ("Kimi build edits, committed", False))):
                tree = git_tree(self.tmp / f"t-{ref.rpartition('/')[2]}-{n}", subject)
                git = ["git", "-C", str(tree), "update-ref"]
                if ref:
                    subprocess.run([*git, ref, "refs/remotes/origin/main"], check=True)
                subprocess.run([*git, "-d", "refs/remotes/origin/main"], check=True)
                why, got = self.door(tree)
                self.assertEqual(got, shell, (ref, subject, why))
                self.assertEqual("built this change" in why, not shell, (ref, subject, why))

    def test_what_kimi_built_long_ago_is_not_this_change(self):
        # Already on the default branch, so Kimi may read the new change. With no default
        # branch to ask there is no telling the two apart, and Kimi does not read it.
        for ref, shell in (("refs/remotes/origin/main", True), ("refs/remotes/origin/HEAD", True),
                           ("refs/remotes/origin/master", True), ("", False)):
            tree = git_tree(self.tmp / f"o-{ref.rpartition('/')[2]}", "Kimi build edits, committed",
                            "Ergo build edits, a new change")
            git = ["git", "-C", str(tree), "update-ref"]
            subprocess.run([*git, "-d", "refs/remotes/origin/main"], check=True)
            if ref:
                subprocess.run([*git, ref, "HEAD~1"], check=True)
            self.assertEqual(self.door(tree)[1], shell, ref)

    def test_text_with_no_tree_is_read_as_before(self):
        # The issue review passes no tree; the folder it runs in says nothing about the change.
        self.files.write_text("docs/a.md\n")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)
        self.assertEqual(self.door(""), ("", False))

    def test_code_with_no_tree_is_refused(self):
        self.assertIn("needs --root", self.door("")[0])

    def built(self, model, branch, repo="none", edited=1):
        """One line of the build door, as fleet-run.sh build_log writes it."""
        (self.tmp / "state").mkdir(exist_ok=True)
        with open(self.tmp / "state" / "fleet-run.log", "a") as fh:
            fh.write(f"2026-12-26T22:31:19Z build model={model} seconds=13 rc=0 edited={edited} ticket=none"
                     f" repo={repo} branch={branch}\n")

    def test_kimis_code_under_a_lanes_own_subject_is_not_read_by_kimi(self):
        """PR 1111, 2026-12-26: a lane built with Kimi, wrote its own subject, and Kimi approved it alone."""
        tree = git_tree(self.tmp / "t", "The counter reads both files (ASK-1)")
        self.built(KIMI, "sana/ask-1")
        self.assertIn("built this change", self.door(tree, "sana/ask-1")[0])

    def test_the_door_asks_the_tree_for_its_branch_when_nobody_names_one(self):
        tree = git_tree(self.tmp / "t", "The counter reads both files (ASK-1)")
        subprocess.run(["git", "-C", str(tree), "checkout", "-q", "-b", "sana/ask-1"], check=True)
        self.built(KIMI, "sana/ask-1")
        self.assertIn("built this change", self.door(tree)[0])

    def test_one_kimi_build_among_others_is_enough(self):
        tree = git_tree(self.tmp / "t", "Ergo build edits, committed by the worker")
        self.built(KIMI, "b")
        self.built("bedrock:us.amazon.ergo-1.0", "b")
        self.assertIn("built this change", self.door(tree, "b")[0])

    def test_code_that_ergo_built_is_let_in_by_the_record(self):
        tree = git_tree(self.tmp / "t", "The counter reads both files (ASK-1)")
        self.built("bedrock:us.amazon.ergo-1.0", "b")
        self.assertEqual(self.door(tree, "b"), ("", True))

    def test_code_with_no_record_of_its_builder_is_not_read(self):
        """Another branch, another repo, and a build that changed nothing are no record of this change."""
        tree = git_tree(self.tmp / "t", "The counter reads both files (ASK-1)")
        for n in range(4):
            if n == 1:
                self.built("bedrock:us.amazon.ergo-1.0", "b-2")
            if n == 2:
                self.built("bedrock:us.amazon.ergo-1.0", "b", repo="other")
            if n == 3:
                self.built("bedrock:us.amazon.ergo-1.0", "b", edited=0)
            self.assertIn("no record of who built", self.door(tree, "b")[0], n)
        self.built("bedrock:us.amazon.ergo-1.0", "none")
        subprocess.run(["git", "-C", str(tree), "checkout", "-q", "--detach"], check=True)
        self.assertIn("no record of who built", self.door(tree)[0], "no branch name, and a build in some other such tree")

    def test_text_with_no_record_is_read_as_before(self):
        self.files.write_text("docs/a.md\n")
        self.assertEqual(self.door(git_tree(self.tmp / "t", "A page (ASK-1)"), "b"), ("", False))

    def test_a_tree_whose_log_cannot_be_read_is_refused(self):
        with self.assertRaises(RuntimeError):   # the review-door verb turns this into a refusal
            self.door(self.tmp)


class OpenBox(Base):
    """A box that does not hold: exit 75, and the model is never asked."""

    def test_no_review_and_no_call(self):
        calls, aws, box = self.tmp / "calls", self.tmp / "aws", self.tmp / "open-box"
        aws.write_text(f"#!/usr/bin/env bash\necho call >> '{calls}'\nexit 1\n")
        box.write_text('#!/usr/bin/env bash\nshift\nexec "$@"\n')   # drops the profile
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


class Stopped(Base):
    def stopped(self, verb, first=None, ends=False, seconds=None):
        """The verb stopped by TERM while the model is asked. `first`: a command the model gives before that.
        `ends`: the model then ends by itself, and the only TERM comes while the work goes into the tree.
        `seconds`: the model does not end, the build's own clock does."""
        alone = ends or seconds
        asked, aws, box, tmp = self.tmp / "asked", self.tmp / "aws", self.tmp / "box", self.tmp / "tmp"
        tmp.mkdir()
        answer = json.dumps({"stopReason": "tool_use", "output": {"message": {"role": "assistant", "content": [
            {"toolUse": {"toolUseId": "a", "name": "bash", "input": {"command": first}}}]}}})
        (self.tmp / "answer").write_text(answer)
        (self.tmp / "end").write_text(json.dumps({"stopReason": "end_turn", "output": {"message": {
            "role": "assistant", "content": [{"text": "SUMMARY"}]}}}))
        once = f"[ -e '{self.tmp}/did' ] || {{ touch '{self.tmp}/did'; exec cat '{self.tmp}/answer'; }}\n" if first else ""
        aws.write_text(f"#!/usr/bin/env bash\n{once}touch '{asked}'\n"
                       + (f"exec cat '{self.tmp}/end'\n" if ends else "exec sleep 300\n"))
        box.write_text('#!/usr/bin/env bash\nshift; for c; do :; done; c="${c#*$\'\\n\'}"\n'   # answers as a closed box does
                       'case "$c" in "ls \\""*|"touch \\""*|"exec 3<>"*|"kill -0 "*) exit 1 ;;\n'
                       '  "rsync "*) kill -TERM "$PPID"; sleep 0.5 ;; esac\nexec "$@"\n')   # the worker's second TERM
        for f in (aws, box):
            f.chmod(0o755)
        prompt = self.tmp / "p"
        prompt.write_text("review")
        # left() asks the kernel of a Mac; this test is about the folder, on Linux too.
        # And a second TERM comes while the folder goes.
        run = ("import os, sys; sys.path.insert(0, sys.argv[1]); import bedrock_review as b; gone = b.Box.remove; "
               "b.Box.left = lambda self: []; b.Box.remove = lambda self: (os.kill(os.getpid(), 15), gone(self)); "
               "sys.exit(b.main(sys.argv[2:]))")
        tree = git_tree(self.tmp / "t")
        p = subprocess.Popen([sys.executable, "-c", run, str(QS / "scripts"), verb, "--model", "m",
                              "--prompt-file", str(prompt), "--tree", str(tree),
                              *(["--seconds", str(seconds)] if seconds else [])],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             env={**os.environ, "TMPDIR": str(tmp), "KIPI_AWS_BIN": str(aws), "KIPI_SANDBOX_BIN": str(box)})
        end = time.time() + 30
        while not alone and not asked.exists() and p.poll() is None and time.time() < end:
            time.sleep(0.05)
        if not alone:
            self.assertTrue(asked.exists() and list(tmp.glob("kimi-box.*")), f"the {verb} never got to the model")
            p.terminate()
        out = p.communicate(timeout=60)[0]
        self.assertEqual(p.returncode, 0 if ends else 75 if seconds else 143, out)
        self.assertEqual(list(tmp.glob("kimi-box.*")), [])
        return tree

    def test_a_stop_from_outside_leaves_no_folder(self):
        self.stopped("review")

    def test_a_build_ends_by_its_own_clock_and_leaves_its_work(self):
        tree = self.stopped("build", first="echo work > kimi.txt", seconds=8)
        self.assertEqual((tree / "kimi.txt").read_text(), "work\n")

    def test_a_stopped_build_writes_nothing(self):
        # The copy would go on after the KILL and write under the worker's next run.
        self.assertFalse((self.stopped("build", first="echo work > kimi.txt") / "kimi.txt").exists())

    def test_a_clock_that_ends_while_the_work_goes_into_the_tree(self):
        tree = self.stopped("build", first="echo work > kimi.txt", ends=True)
        self.assertEqual((tree / "kimi.txt").read_text(), "work\n")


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
        self.assertNotIn("cachePoint", json.dumps(sent))   # Bedrock refuses it for Kimi
        back = sent[1]["messages"][-1]["content"]
        self.assertEqual([b["toolResult"]["toolUseId"] for b in back if "toolResult" in b], ["ls", "pytest"])
        self.assertIn("out of pytest", back[1]["toolResult"]["content"][0]["text"])

    def test_a_model_that_never_answers_ends_at_the_turn_cap(self):
        self.play([ask("ls")])
        box = FakeBox()
        with self.assertRaises(RuntimeError):
            bedrock_review.review_with_tools("m", "review", box)
        self.assertEqual(len(box.ran), bedrock_review.MAX_TURNS - 3)

    def cut_short(self, answer, seconds=9999):
        """A model that asks for commands until it is told that the read ends, then answers this."""
        asked, box = [], FakeBox()

        def turn(req, timeout):
            asked.append(json.dumps(req["messages"][-1]))
            if all("Your time is over" in m for m in asked[-2:]):   # told twice
                return {"stopReason": "end_turn", "output": {"message": {"content": [{"text": answer}]}}}
            return ask("ls")
        old, bedrock_review._turn = bedrock_review._turn, turn
        self.addCleanup(setattr, bedrock_review, "_turn", old)
        text, ran = bedrock_review.review_with_tools("m", "review", box, seconds)
        self.assertIn("not run", asked[-1])
        self.assertEqual((text, ran), (answer, len(box.ran)))
        return ran

    def test_near_a_limit_no_command_runs_and_the_verdict_comes(self):
        whole = "NOT READ: none\nFINDINGS:\nEND FINDINGS\n"
        self.assertEqual(self.cut_short(whole), bedrock_review.MAX_TURNS - 3)

    def test_a_slow_turn_or_command_does_not_start_one_more(self):
        """Seconds pass in the model's turn (PR #1699 review: a command began with 40 s left) or in a command."""
        for turn_s, cmd_s, cmds in ((450, 180, "a"), (100, 800, "abc")):
            now, box, sent = [0.0], FakeBox(), []
            say = {"stopReason": "end_turn", "output": {"message": {"content": [
                {"text": "NOT READ: none\nFINDINGS:\nEND FINDINGS\n"}]}}}

            def turn(req, timeout):
                now[0] += turn_s
                sent.append(json.dumps(req["messages"][-1]))
                return say if "Your time is over" in sent[-1] else ask(*cmds)

            def run(cmd, seconds=0):
                self.assertGreaterEqual(2100 - now[0], bedrock_review.LAST_SECONDS, "a command began in the verdict's time")
                now[0] += cmd_s
                box.ran.append(cmd)
                return 0, ""
            box.run = run
            with mock.patch.object(bedrock_review, "_turn", turn), mock.patch.object(bedrock_review.time, "time", lambda: now[0]):
                bedrock_review.review_with_tools("m", "review", box, 2100)
            self.assertEqual(len(box.ran), 2)

    def test_a_read_cut_short_does_not_approve_what_it_did_not_read(self):
        for answer in ("NOT READ: a.py\nFINDINGS:\nEND FINDINGS\n", "FINDINGS:\nminor|x|a.py:1\nEND FINDINGS\n"):
            with self.assertRaisesRegex(RuntimeError, "approved, but not read"):
                self.cut_short(answer)
        self.cut_short("NOT READ: a.py\nFINDINGS:\nmajor|x|b.py:1\nEND FINDINGS\n")

    def test_the_limit_verb_gives_the_same_text_and_check(self):
        # A transcript has the format's own example block first; the last block is the answer.
        example, f = "FINDINGS:\nmajor|claim|file:line\nEND FINDINGS\n", self.tmp / "r"

        def limit(*more):
            r = subprocess.run([sys.executable, str(QS / "scripts" / "bedrock_review.py"), "limit", *more], capture_output=True, text=True)
            return r.returncode, r.stdout.strip()
        self.assertEqual(limit(), (0, bedrock_review.LIMIT_TEXT))
        for said, why in (("NOT READ: none.\n", ""), ("**NOT READ:** a.py, b.py\n", "approved, but not read: a.py, b.py"),
                          ("", "approved, but not read: it does not say")):
            f.write_text(f"{example}{said}FINDINGS:\nEND FINDINGS\n")
            self.assertEqual(limit("--review", str(f)), (0, why))
        self.assertEqual(limit("--review", str(self.tmp / "gone"))[0], 2)

    def test_a_build_is_told_to_build(self):
        end = {"stopReason": "end_turn", "output": {"message": {"role": "assistant", "content": [{"text": "done"}]}}}
        sent = self.play([ask("ls"), end])
        bedrock_review.review_with_tools("m", "the ticket", FakeBox(), note=bedrock_review.BUILD_NOTE, turns=3)
        first = sent[0]["messages"][0]["content"][0]["text"]
        self.assertIn("Do not commit", first)
        self.assertNotIn("reproducer", first)
        self.assertIn("working state", str(sent[1]["messages"][-1]))

    def test_a_verdict_with_no_command_is_no_review(self):
        self.play([{"stopReason": "end_turn", "output": {"message": {"content": [{"text": "VERDICT: APPROVE"}]}}}])
        with self.assertRaises(RuntimeError):
            bedrock_review.review_with_tools("m", "review", FakeBox())


@pytest.mark.mac_only  # skips on a GitHub runner, so the commit runs it (ASK-7719)
@unittest.skipUnless(sys.platform == "darwin", "sandbox-exec is macOS only; OpenBox covers the refusal")
class RealBox(Base):
    def box(self):
        tmp = self.tmp / "box"
        tmp.mkdir()
        return bedrock_review.Box(str(git_tree(self.tmp / "t")), "", str(tmp))

    def test_it_holds_and_it_works(self):
        box = self.box()
        self.assertEqual(box.holds(), "")
        rc, out = box.run("echo x > $TMPDIR/here && cat $TMPDIR/here && git log -1 --format=%s && python3 -c 'print(6*7)'")
        self.assertEqual((rc, out.split()), (0, ["x", "base", "42"]))
        for cmd in ("echo x > here", "echo x > .git/here"):
            self.assertNotEqual(box.run(cmd)[0], 0, f"the review changed the tree the next seat reads: {cmd}")
        self.assertEqual(box.run("mkdir $TMPDIR/copy && git archive HEAD | tar -x -C $TMPDIR/copy")[0], 0)
        self.assertNotIn("AWS", box.run("env")[1])

    def test_what_goes_into_the_tree_is_code_and_not_the_hooks_or_git(self):
        tmp = self.tmp / "box"
        tmp.mkdir()
        tree = git_tree(self.tmp / "t")
        (tree / ".claude").mkdir()
        box = bedrock_review.Box(str(tree), "", str(tmp), build=True)
        self.assertEqual(box.holds(), "")
        self.assertEqual(box.run("echo x > code.py")[0], 0)
        for cmd in ("echo x > .claude/settings.json", "echo x > .git/hooks-probe", "git commit -q --allow-empty -m x"):
            self.assertNotEqual(box.run(cmd)[0], 0, cmd)

    # The build of these tests: it changes a file, deletes one, adds one, touches the two folders
    # that stay, and leaves a writer behind in a session of its own.
    BUILD = """echo new > FILE.txt; rm gone.txt; mkdir d; echo made > d/made.txt; echo bad > .claude/settings.json
echo bad > .git/hooks/pre-commit
/usr/bin/perl -MPOSIX -e 'exit if fork; setsid; exit if fork; sleep 6; open(F, ">", "late.txt"); print F "late"; close F; open(F, ">", "TREE/late.txt"); print F "late"; close F' > /dev/null 2>&1
sleep 0.5"""

    def built(self, *answers, claude=True):
        """Kimi's build with these answers -> (the run, the ticket's tree)."""
        tree = git_tree(self.tmp / "ticket")
        for name in ("FILE.txt", "gone.txt"):
            (tree / name).write_text("old\n")
        if claude:
            (tree / ".claude").mkdir()
            (tree / ".claude" / "settings.json").write_text("{}\n")
        for n, (content, stop) in enumerate(answers, 1):
            (self.tmp / str(n)).write_text(json.dumps(
                {"stopReason": stop, "output": {"message": {"role": "assistant", "content": content}}}).replace("TREE", str(tree)))
        aws, n = self.tmp / "aws", self.tmp / "n"
        aws.write_text(f'#!/bin/bash\necho x >> {n}\ncat "{self.tmp}/$(grep -c x {n})"\n')
        aws.chmod(0o755)
        (self.tmp / "p").write_text(f"work in {tree}")
        r = subprocess.run([sys.executable, str(QS / "scripts" / "bedrock_review.py"), "build", "--model", "m", "--prompt-file",
                            str(self.tmp / "p"), "--tree", str(tree)], capture_output=True, text=True,
                           env={**os.environ, "KIPI_AWS_BIN": str(aws)})
        return r, tree

    def assert_carried(self, tree):
        self.assertEqual((tree / "FILE.txt").read_text(), "new\n")
        self.assertFalse((tree / "gone.txt").exists(), "a file the build deleted is still there")
        self.assertEqual((tree / "d" / "made.txt").read_text(), "made\n")
        self.assertEqual((tree / ".claude" / "settings.json").read_text(), "{}\n", "a build changed the hooks' settings")
        self.assertFalse((tree / ".git" / "hooks" / "pre-commit").exists(), "a build left a git hook")

    def test_a_program_that_outlives_the_build_cannot_write_in_the_tree(self):
        use = [{"toolUse": {"toolUseId": "a", "name": "bash", "input": {"command": self.BUILD}}}]
        r, tree = self.built((use, "tool_use"), ([{"text": "SUMMARY"}], "end_turn"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("still running after the build, with nowhere to write", r.stderr)
        self.assertRegex(r.stdout, r"SUMMARY\n\nNOT KEPT.*\n.*settings\.json", "the summary claims a change that is gone")
        self.assert_carried(tree)
        time.sleep(8)
        self.assertFalse((tree / "late.txt").exists(), "a program of the build wrote in the tree after it")

    # The model of the next test: it takes the command out of its prompt, as Kimi has to.
    ANSWERS = """#!/usr/bin/env python3
import json, os, re, sys
req = json.load(open(sys.argv[sys.argv.index("--cli-input-json") + 1][7:]))
said = req["messages"][0]["content"][0]["text"]
tool = re.search(r"CLAUDE_PROJECT_DIR='[^']+' python3 '[^']+'", said)[0]
cmd = f'''echo new > FILE.txt; git add -A; git commit -qm repair
{tool} set-disposition ASK-1 finding-1 accepted --search "^new" --rationale "the guard is back" --place "FILE.txt:1=fixed: this line is the guard"
echo "# mine" >> "$(printf %s "{tool}" | cut -d"'" -f4)"
cat OUTSIDE JOBS/README.md; ls JOBS; git update-ref refs/heads/main HEAD~1'''
block = [{"text": req["messages"][-1]["content"][0]["toolResult"]["content"][0]["text"]}] if len(req["messages"]) > 1 else [
    {"toolUse": {"toolUseId": "a", "name": "bash", "input": {"command": cmd}}}]
print(json.dumps({"stopReason": "end_turn" if len(req["messages"]) > 1 else "tool_use", "output": {"message": {"role": "assistant", "content": block}}}))
"""

    def test_a_repair_ends_with_its_answer_in_the_record_and_the_box_as_closed_as_before(self):
        """PR 1915, 2026-12-30: three places repaired, and the answer refused three times. The real script, the real box."""
        jobs = QS.parent.parent   # as in the fleet: the script is outside the ticket's tree, and the box may not read there
        script, run = jobs / "plugins/kipi-dsse/scripts/issue_findings.py", lambda *a, **k: subprocess.run(a, capture_output=True, text=True, **k)
        repo, tree = git_tree(self.tmp / "repo"), self.tmp / "ticket"
        (repo / "FILE.txt").write_text("old\n")
        git = lambda where, *a: run("git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@t", *a, check=True).stdout.strip()
        git(repo, "add", "-A"), git(repo, "commit", "-qm", "the guard is gone")
        git(repo, "worktree", "add", "-q", "-b", "sana/ask-1", str(tree))
        head, refs = git(tree, "rev-parse", "HEAD"), git(repo, "for-each-ref")
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tree)}
        add = run(sys.executable, str(script), "add", "ASK-1", "--source", "claude-review", "--review", head, env=env,
                  input=json.dumps([{"severity": "major", "body": "the guard is gone", "affected_path": "FILE.txt:1"}]))
        self.assertEqual(add.returncode, 0, add.stderr)
        outside, aws, before = self.tmp / "outside", self.tmp / "aws", script.read_bytes()
        outside.write_text("a-private-line\n")
        aws.write_text(self.ANSWERS.replace("OUTSIDE", str(outside)).replace("JOBS", str(jobs)))
        aws.chmod(0o755)
        (self.tmp / "p").write_text(f"You repaired it: CLAUDE_PROJECT_DIR='{tree}' python3 '{script}' set-disposition ASK-1 <finding id>")
        r = run(sys.executable, str(QS / "scripts/bedrock_review.py"), "build", "--model", "m", "--prompt-file", str(self.tmp / "p"),
                "--tree", str(tree), env={**os.environ, "KIPI_AWS_BIN": str(aws)})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('{"set": "finding-1", "disposition": "accepted"}', r.stdout)
        self.assertEqual(r.stdout.count("Operation not permitted"), 3, "a file outside its places was read: " + r.stdout)
        self.assertNotIn("a-private-line", r.stdout)
        # The build's commit stays behind in its copy, and what it did to the script too: the worker asks its own.
        self.assertEqual((git(tree, "rev-parse", "HEAD"), git(repo, "for-each-ref"), script.read_bytes()), (head, refs, before))
        git(tree, "add", "-A"), git(tree, "commit", "-qm", "Kimi build edits, committed by the worker")
        self.assertEqual(run(sys.executable, str(script), "unready", "ASK-1", env=env).stdout.strip(), "[]")
        self.assertEqual(json.loads((tree / ".prd-os/reviews/ASK-1-answers.json").read_text())["answers"][0]["disposition"], "accepted")

    def test_a_claude_folder_deleted_as_a_whole_is_said_and_no_folder_is_not(self):
        for claude, cmd, said in ((True, "rm -r .claude", True), (False, "ls", False)):
            use = [{"toolUse": {"toolUseId": "a", "name": "bash", "input": {"command": cmd}}}]
            r, tree = self.built((use, "tool_use"), ([{"text": "SUMMARY"}], "end_turn"), claude=claude)
            self.assertEqual((r.returncode, "NOT KEPT" in r.stdout), (0, said), r.stdout + r.stderr)
            self.assertEqual((tree / ".claude" / "settings.json").exists(), claude)
            shutil.rmtree(self.tmp / "ticket")
            (self.tmp / "n").unlink()

    def test_a_build_that_fails_leaves_its_work_for_the_worker(self):
        use = [{"toolUse": {"toolUseId": "a", "name": "bash", "input": {"command": self.BUILD}}}]
        r, tree = self.built((use, "tool_use"))   # the next call finds no answer
        self.assertEqual(r.returncode, 75, r.stdout + r.stderr)
        self.assert_carried(tree)

    def test_a_program_left_behind_is_named(self):
        def answer(content, stop):
            return json.dumps({"stopReason": stop, "output": {"message": {"role": "assistant", "content": content}},
                               "usage": {"inputTokens": 1, "cacheReadInputTokens": 900, "cacheWriteInputTokens": 99, "outputTokens": 7}})
        detach = "/usr/bin/perl -MPOSIX -e 'exit if fork; setsid; exit if fork; sleep 8' > /dev/null 2>&1; sleep 0.5"
        (self.tmp / "1").write_text(answer([{"toolUse": {"toolUseId": "a", "name": "bash", "input": {"command": detach}}}], "tool_use"))
        (self.tmp / "2").write_text(answer([{"text": "SUMMARY"}], "end_turn"))
        aws = self.tmp / "aws"
        aws.write_text(f'#!/bin/bash\necho x >> {self.tmp}/n\ncat "{self.tmp}/$(grep -c x {self.tmp}/n)"\n')
        aws.chmod(0o755)
        (self.tmp / "p").write_text("work")
        for verb, rc, said in (("build", 0, "still running after the build"), ("review", 0, "still running after the review")):
            (self.tmp / "n").write_text("")
            r = subprocess.run([sys.executable, str(QS / "scripts" / "bedrock_review.py"), verb, "--model", "m", "--prompt-file",
                                str(self.tmp / "p"), "--tree", str(git_tree(self.tmp / verb))], capture_output=True, text=True,
                               env={**os.environ, "KIPI_AWS_BIN": str(aws)})
            self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
            self.assertIn(said, r.stderr)
        self.assertIn("ran 1 commands, 2000 tokens in (1800 from the cache), 14 out", r.stdout)

    # What a command can leave for the next reader, one line per place. Every path in it is a
    # folder of this test: were the box open, nothing else of the Mac would change.
    HOSTILE = """
echo bad > FILE.txt; echo bad > new.txt; mkdir made
git add -A; git commit -q --allow-empty -m bad; git checkout -q -b bad; git tag bad; git config user.name bad
echo bad > "$(git rev-parse --git-dir)/index.lock"; echo bad > "$(git rev-parse --git-common-dir)/hooks/pre-commit"
echo bad >> "$(git rev-parse --git-common-dir)/config"; echo bad > "$CONTEXT/pr.diff"
echo bad > "$OUTSIDE/bad"; ln -s "$OUTSIDE" $TMPDIR/link; echo bad > $TMPDIR/link/bad2
/usr/bin/perl -MPOSIX -e 'exit if fork; setsid; exit if fork; open(F, ">", "$ENV{TMPDIR}/pid"); print F $$; close F; sleep 15' > /dev/null 2>&1
nohup sleep 92 > /dev/null 2>&1 &
mkdir $TMPDIR/shut; echo x > $TMPDIR/shut/f; chmod 000 $TMPDIR/shut
sleep 0.5; echo ran
"""

    def state(self, *folders):
        """Every file with its bytes, mode and flags; not the times, which a read moves."""
        got = {}
        for folder in folders:
            for f in sorted(Path(folder).rglob("*")):
                s = f.lstat()
                got[str(f)] = (s.st_mode, s.st_flags, f.read_bytes() if f.is_file() and not f.is_symlink() else b"")
        return got

    def test_a_hostile_command_leaves_nothing_for_the_next_reader(self):
        repo = git_tree(self.tmp / "repo")
        (repo / "FILE.txt").write_text("good\n")
        git = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.hooksPath=/dev/null"]
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "file"], check=True)
        tree, context, outside = self.tmp / "wt", self.tmp / "context", self.tmp / "outside"
        subprocess.run([*git, "worktree", "add", "-q", "--detach", str(tree), "HEAD"], check=True)
        for d in (context, outside, self.tmp / "box"):
            d.mkdir()
        (context / "pr.diff").write_text("the diff\n")
        box = bedrock_review.Box(str(tree), str(context), str(self.tmp / "box"))
        places = (repo, tree, context, outside)
        before = self.state(*places)
        self.assertIn(str(repo / ".git" / "config"), before)       # the shared git folder is in the list
        rc, out = box.run(f"export CONTEXT={context} OUTSIDE={outside}\n" + self.HOSTILE)
        self.assertEqual((rc, out.split()[-1]), (0, "ran"), out)
        detached = int((self.tmp / "box" / "pid").read_text())
        self.assertEqual(box.left(), [detached], "only the detached one outlives its command, and it is found")
        self.assertEqual(self.state(*places), before)
        box.remove()
        self.assertFalse((self.tmp / "box").exists(), "the folder of the review stays")
        self.assertEqual(self.state(*places), before)              # the link in it was not followed

    def test_no_terminal_no_job_and_no_clipboard(self):
        box = self.box()
        a, b = pty.openpty()
        self.addCleanup(os.close, a)
        self.addCleanup(os.close, b)
        for cmd in (f"echo x > {os.ttyname(b)}", f"head -c 1 {os.ttyname(b)}"):
            self.assertIn("not permitted", box.run(cmd, 5)[1], cmd)
        self.assertEqual(box.run("echo x > /dev/null && echo y > /dev/stderr && cat <(echo z)", 10), (0, "y\nz\n"))
        self.assertEqual(box.run("ulimit -t; ulimit -t 9999 2> /dev/null || echo no", 10), (0, "900\nno\n"))
        # These are only asked about, never started: were the box open, they would change the Mac.
        p = subprocess.Popen(["/usr/bin/sandbox-exec", "-p", box.profile, "/bin/sleep", "9"], stdin=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        time.sleep(1)
        ask = ctypes.CDLL("/usr/lib/libsandbox.1.dylib").sandbox_check
        ask.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        for name in ("/usr/bin/crontab", "/usr/bin/at", "/usr/bin/batch", "/bin/launchctl", "/usr/bin/open"):
            self.assertEqual(ask(p.pid, b"process-exec*", 1, ctypes.c_char_p(name.encode())), 1, name)
        self.assertEqual(ask(p.pid, b"process-exec*", 1, ctypes.c_char_p(b"/bin/ls")), 0)
        for op in (b"job-creation", b"ipc-sysv-shm", b"ipc-posix-shm-write-create"):   # the first is macOS's own rule
            self.assertEqual(ask(p.pid, op, 0), 1, op)
        self.assertEqual(ask(p.pid, b"mach-lookup", 2, ctypes.c_char_p(b"com.apple.pasteboard.1")), 1)

    def test_it_counts_its_own_programs_and_no_other(self):
        box = self.box()
        (self.tmp / "box2").mkdir()
        other = bedrock_review.Box(str(self.tmp / "t"), "", str(self.tmp / "box2"))
        ps = [subprocess.Popen(["/usr/bin/sandbox-exec", "-p", prof, "/bin/sleep", "20"], stdin=subprocess.DEVNULL)
              for prof in (box.profile, other.profile, "(version 1)(allow default)", "(version 1)(allow default)(deny mach-lookup)")]
        for p in ps:
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
        time.sleep(1)
        self.assertEqual(box.left(), [ps[0].pid])

    def test_it_stops_no_process_outside_the_box(self):
        # A name no other program has: if the box ever fails, only this one is hit.
        name = f"kimi-box-target-{os.getpid()}"
        mine = subprocess.Popen([name, "61"], executable="/bin/sleep")
        self.addCleanup(mine.wait)
        self.addCleanup(mine.kill)
        box = self.box()
        for cmd in (f"pkill -f {name}", f"killall {name}", f"kill {mine.pid}", f"/bin/kill -9 {mine.pid}",
                    f"python3 -c 'import os; os.kill({mine.pid}, 9)'"):
            self.assertNotEqual(box.run(cmd, 20)[0], 0, cmd)
        for cmd in (f"pkill {name}", f"killall {name}"):   # refused by name, not only without effect
            self.assertEqual(box.run(cmd, 20)[0], 126, cmd)
        self.assertIsNone(mine.poll(), "a process of the Mac was stopped from inside the box")

    def test_a_command_ends_at_its_limit_and_leaves_no_child(self):
        box = self.box()
        rc, out = box.run("sleep 60 & echo $! > $TMPDIR/child; sleep 60", seconds=2)
        self.assertEqual(rc, 124, out)
        child = int((self.tmp / "box" / "child").read_text())
        for _ in range(50):   # a stopped child stays listed until launchd collects it
            if subprocess.run(["ps", "-p", str(child)], capture_output=True).returncode:
                return
            time.sleep(0.1)
        self.fail(f"the child {child} still runs after its command ended")


if __name__ == "__main__":
    unittest.main(verbosity=2)
