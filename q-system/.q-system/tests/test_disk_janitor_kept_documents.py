#!/usr/bin/env python3
"""ASK-7562: tmp-mktemp-shell keeps a no-git folder that holds a person's file.

Every case runs the real script on a temp HOME and temp folder.
"""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_disk_janitor_reclaim import SCRIPT, Env, age  # noqa: E402

RULE = "tmp-mktemp-shell"


def run(e, low_disk, as_json=True):
    env = dict(os.environ, JANITOR_HOME=e.home, JANITOR_TMPBASE=e.tmpbase,
               JANITOR_SYSTMP=e.systmp, JANITOR_CLAUDETMP=e.claude,
               JANITOR_LIVE="[]", JANITOR_NO_NOTIFY="1",
               JANITOR_FREE_GB="1" if low_disk else "100",
               JANITOR_NO_OPENFILES="1", JANITOR_NO_UV="1")
    mode = ["--floor-check", "--floor-gb", "5"] if low_disk else ["--apply"]
    argv = [sys.executable, SCRIPT] + mode + ["--rules", RULE]
    if as_json:
        argv.append("--json")
    return subprocess.run(argv, capture_output=True, text=True, env=env, timeout=120)


class KeptDocuments(unittest.TestCase):
    def make_pair(self, e, label, hours):
        doc = os.path.join(e.T, "tmp.Docs" + label)
        plain = os.path.join(e.T, "tmp.Plain" + label)
        report = os.path.join(doc, "a", "b", "report.PDF")
        os.makedirs(os.path.dirname(report))
        with open(report, "w") as fh:
            fh.write("work")
        os.makedirs(os.path.join(plain, "a", "b"))
        for name in ("note.txt", "pixel.png"):
            with open(os.path.join(plain, "a", "b", name), "w") as fh:
                fh.write("disposable")
        age(doc, hours)
        age(plain, hours)
        return doc, plain, report

    def test_documents_stay_in_both_runs_and_plain_files_go(self):
        for low_disk, hours, label in ((True, 7, "Floor1"), (False, 24 * 8, "Daily1")):
            with self.subTest(low_disk=low_disk):
                e = Env()
                self.addCleanup(e.td.cleanup)
                doc, plain, report = self.make_pair(e, label, hours)
                r = run(e, low_disk)
                self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
                summary, _ = json.JSONDecoder().raw_decode(r.stdout.lstrip())
                self.assertTrue(os.path.isfile(report), r.stdout)
                self.assertFalse(os.path.exists(plain), r.stdout)
                self.assertEqual(summary["kept_documents"],
                                 ["%s: holds %s" % (doc, report)])
                self.assertEqual(summary["rules"][RULE].get("skip-documents"), 1)
                if not low_disk:
                    printed = run(e, low_disk, as_json=False)
                    self.assertEqual(printed.returncode, 0, printed.stderr + printed.stdout)
                    self.assertIn("kept for documents: 1 (", printed.stdout)
                    self.assertIn(doc, printed.stdout)
                    self.assertIn("report.PDF", printed.stdout)


if __name__ == "__main__":
    unittest.main()
