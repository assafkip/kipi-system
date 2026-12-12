#!/usr/bin/env python3
"""ASK-1846, PR #1123 round 1 (major): pr-owner's own merge keeps a merge parent outside
the base, the way automerge_arm does.

merge_method runs the REAL pr-verdict-lib.sh helper through bash, with a fake gh first on
PATH, so this pins the wiring between the two callers, not a copy of the rule. merge() is
then driven with gh_write captured, so the method that reaches GitHub is the one asserted.
CONTROL FIRST: no merge commit -> --squash. Nothing calls GitHub.
"""
import importlib.util
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
spec = importlib.util.spec_from_file_location("pr_owner", SCRIPTS / "pr-owner.py")
po = importlib.util.module_from_spec(spec)
spec.loader.exec_module(po)

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")
    print(("  ok: " if got == want else "  FAIL: ") + name)


TMP = Path(tempfile.mkdtemp())
BIN = TMP / "bin"
BIN.mkdir()
(TMP / "repo").mkdir()
MERGES = TMP / "merges"
(BIN / "gh").write_text(
    "#!/usr/bin/env bash\n"
    "case \"$*\" in\n"
    "  'pr view '*baseRefName*) echo main ;;\n"
    "  'api repos/{owner}/{repo}/pulls/'*) cat \"$FAKE_MERGES\" ;;\n"
    "  'api repos/{owner}/{repo}/compare/main...p-outside'*) echo diverged ;;\n"
    "  'api repos/{owner}/{repo}/compare/main...'*) echo behind ;;\n"
    "esac\nexit 0\n")
(BIN / "gh").chmod(0o755)
ENV = dict(os.environ, PATH=f"{BIN}:{os.environ['PATH']}", FAKE_MERGES=str(MERGES))
CWD = str(TMP / "repo")

MERGES.write_text("")
check("control: no merge commit -> --squash", po.merge_method("9", CWD, ENV), "--squash")
MERGES.write_text("m1 p-in-main\n")
check("a merge from main -> --squash", po.merge_method("9", CWD, ENV), "--squash")
MERGES.write_text("m1 p-in-main\nm2 p-outside\n")
check("a merge parent outside main -> --merge", po.merge_method("9", CWD, ENV), "--merge")

# merge() sends what merge_method answered.
sent = []
REAL_RUN = po.run


def fake_run(argv, timeout=120, env=None, cwd=None):
    if argv[:3] == ["gh", "pr", "view"]:
        return 0, '{"url": "https://github.com/o/r/pull/9", "headRefOid": "h9", "state": "OPEN", "autoMergeRequest": {"x": 1}}', ""
    return REAL_RUN(argv, timeout=timeout, env=ENV, cwd=cwd)


po.run = fake_run
po.gh_env = lambda: ENV
po.gh_write = lambda argv, cwd=None, env=None: (sent.append(argv), (0, "", ""))[1]
ok, why = po.merge({"number": 9, "path": CWD, "url": "https://github.com/o/r/pull/9", "head": "h9"})
check("merge() reports armed", ok, True)
check("merge() sends --merge for an outside merge parent", sent[-1], ["pr", "merge", "--auto", "--merge", "9"])

if FAILS:
    print("\n".join(FAILS), file=sys.stderr)
    sys.exit(1)
print("test-pr-owner-merge-method: all passed")
