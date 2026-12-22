#!/usr/bin/env python3
"""The backfill recovers a readable Files line, or writes nothing (ASK-7125).

Every fixture below is a SHAPE COPIED OFF THE LIVE ASK BOARD on 2026-12-15, not
invented: a fixture built from a guess tests the guess. The identifiers in the
case names are the real tickets each shape came from.

The one assertion that matters: a rewrite is only accepted when
parallel_eligibility.dor_files() -- the function kipi-dispatch.sh asks -- can read
it. The backfill proving its own output with its own parser is the failure mode
this file exists to refuse.

Run: python3 q-system/.q-system/scripts/test/test-dor-files-backfill.py
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..")

PASS, FAIL = 0, 0


def ok(name):
    global PASS
    PASS += 1
    print(f"  ok   {name}")


def bad(name, detail=""):
    global FAIL
    FAIL += 1
    print(f"  FAIL {name}\n     {detail}")


def load(name, path):
    sys.path.insert(0, os.path.abspath(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


bf = load("dor_files_backfill", os.path.join(SCRIPTS, "dor-files-backfill.py"))
pe, ps = bf.gate(), bf.prd_split()

DOR = "## Definition of Ready\n\n"

# ASK-6919 / ASK-6647: paths under `**Allowed files**`.
ALLOWED_FILES = DOR + (
    "**Problem.** case-057's investigation/ is untracked by design.\n\n"
    "**Allowed files**\n\n"
    "* q-system/.q-system/scripts/storage-move.py (the existing archive tool)\n"
    "* q-system/.q-system/tests/test_storage_move.py\n\n"
    "**Acceptance**\n\n- [ ] A sha256 manifest is written.\n"
)

# ASK-6690: `**Files.**` with a period, paths as bullets beneath it.
FILES_PERIOD = DOR + (
    "**Problem.** Lifeguard marks every routine failed.\n\n"
    "**Files.**\n\n"
    "* chief/health.py (`cron_fires`)\n"
    "* tests/test_health_routines.py\n\n"
    "**Check that can fail.** Add test_cron_fires_accepts_cron_tz_prefix.\n"
)

# ASK-7112: an UNBOLDED `* Files:` line. _dor_fields returns {} for this section.
UNBOLDED_UNKNOWN = DOR + (
    "* Outcome: learned's scheduled run delivers or is quiet again\n"
    "* Files: decided by the builder from recon; the change lives in chief's repo\n"
    "* Check: the next scheduled learned run delivers\n"
)
# The chief learned-lesson DoR, copied off the board 2026-12-21. Its Files value
# is prose, and the bullets BELOW it are other fields. The block scan used to read
# them as the Files list and mined `q-system/lessons/` out of "Done when" and
# `com.kipi.dispatch` out of "Owner", so the nightly `kipi dor --apply` wrote that
# invented pair onto lesson tickets (ASK-7760; 109 would-write on that dry run).
LESSON = DOR + (
    "* Outcome: the builder names the change from recon\n"
    "* Files: decided by the builder from recon; the change lives in the repo of "
    "this ticket's project\n"
    "* Check: the builder proposes the check that would hold this\n"
    "* Done when: the check is a committed hook, script or test, AND a lesson file "
    "in the fleet's q-system/lessons/ carries held_by pointing at it (K5).\n"
    "* Blast radius: this ticket's project only\n"
    "* Owner: the fleet worker (`kipi work`, com.kipi.dispatch) on this ticket's project\n"
)
UNBOLDED_PATHS = DOR + (
    "* Outcome: the digest stops double-counting.\n"
    "* Files: q-system/.q-system/scripts/daily-linear-digest.py, q-system/.q-system/tests/test_digest.py\n"
    "* Check: python3 q-system/.q-system/tests/test_digest.py\n"
)

# ASK-7127: already readable. Must not be touched.
ALREADY = DOR + (
    "- **Outcome:** the digest is right.\n"
    "- **Files:** q-system/.q-system/scripts/daily-linear-digest.py\n"
    "- **Check:** python3 x.py\n"
)

# ASK-5432 and 4 others: the sanctioned unknown.
UNKNOWN = DOR + (
    "- **Outcome:** the thing works.\n"
    "- **Files:** unknown - needs a recon pass\n"
    "- **Check:** to be written.\n"
)

# ASK-6867 and 2 others: the paths really are outside this repo.
OUTSIDE = DOR + (
    "- **Outcome:** the bot review doc is current.\n"
    "- **Files:** ~/projects/chief/bot-review.md\n"
    "- **Check:** read it.\n"
)

NO_DOR = "Just a description with q-system/.q-system/scripts/a.py in it.\n"


def plan(desc, ident="ASK-FIXTURE"):
    return bf.plan_for({"identifier": ident, "description": desc}, pe, ps)


CASES = [
    ("recovers paths from `**Allowed files**` (ASK-6919, ASK-6647)",
     ALLOWED_FILES, "write"),
    ("recovers paths from `**Files.**` with a period (ASK-6690)",
     FILES_PERIOD, "write"),
    ("recovers paths from an unbolded `* Files:` line (ASK-7127 shape)",
     UNBOLDED_PATHS, "write"),
    ("leaves an already-readable Files line alone (ASK-7127)", ALREADY, "skip"),
    ("leaves the sanctioned unknown alone (ASK-5432 and 4 more)", UNKNOWN, "skip"),
    ("leaves an unbolded line whose value is prose alone (ASK-7112)",
     UNBOLDED_UNKNOWN, "skip"),
    ("never mines a Files list out of the fields below it (lesson DoR, ASK-7760)",
     LESSON, "skip"),
    ("leaves a genuinely-outside-the-repo path alone (ASK-6867 and 2 more)",
     OUTSIDE, "skip"),
    ("leaves a ticket with no DoR to the drafter (48 live tickets)", NO_DOR, "skip"),
]

print("== what the backfill would do to each live shape")
for name, desc, want in CASES:
    got = plan(desc)
    if got["action"] == want:
        ok(f"{name} -> {want}")
    else:
        bad(f"{name} -> {want}", f"got {got['action']}: {got['why']}")

print("== the rewrite is readable BY THE GATE, not by this script")
for name, desc, want in CASES:
    if want != "write":
        continue
    got = plan(desc)
    if got["action"] != "write":
        continue
    files, why = pe.dor_files(got["description"])
    if files:
        ok(f"{name}: gate reads {files}")
    else:
        bad(f"{name}: gate reads the rewrite", f"dor_files said {why!r}")

print("== it adds a line and changes nothing else")
got = plan(ALLOWED_FILES)
if got["action"] != "write":
    bad("the Allowed-files fixture is a write candidate", got["why"])
    print()
    print(f"  {PASS} passed, {FAIL} failed")
    sys.exit(1)
before = [l for l in ALLOWED_FILES.splitlines() if l.strip()]
after = [l for l in got["description"].splitlines() if l.strip()]
if all(l in after for l in before):
    ok("every non-blank original line survives the rewrite")
else:
    bad("every non-blank original line survives",
        f"lost: {[l for l in before if l not in after]}")
if len(after) == len(before) + 1:
    ok("exactly one line was added")
else:
    bad("exactly one line was added", f"{len(before)} -> {len(after)}")

print("== a bare basename is not a declaration")
# `converge.sh` with no directory matches any file with that name, so the gate
# treats it as overlapping everything. Writing it would make the ticket LOOK
# declared and still never go parallel: worse than leaving it alone, because the
# next reader sees a Files line and stops asking.
basename_only = DOR + ("- **Outcome:** x\n"
                       "- **Allowed files:** converge.sh, kipi-dispatch.sh\n")
got = plan(basename_only)
if got["action"] == "skip":
    ok("skips a ticket whose only paths are bare basenames")
else:
    bad("skips bare-basename-only tickets", f"got {got['action']}: {got['why']}")

print("== a phrase with a slash in it is not a path")
# ASK-5765's real Allowed files block, found by the first live dry run: the
# annotation "(before/after)" has a separator and no `..`, so it passed every
# earlier check and the backfill was about to declare an invented path.
phrase = DOR + ("- **Outcome:** x\n"
                "**Allowed files**\n\n"
                "* tests/test_learned_roster_internal.py (before/after)\n"
                "* chief/roster.py\n")
# REVISED, PR #1226 review r1 major 2: it used to write the other two paths and
# drop this token. A silent drop is the narrowing defect, and `before/after` is
# not a path to write either, so the ticket is refused whole and stays sequential.
got = plan(phrase)
if got["action"] == "skip" and "before/after" in got["why"]:
    ok(f"refuses the ticket, naming the token ({got['why']})")
else:
    bad("refuses a ticket whose list holds `before/after`",
        f"{got['action']}: {got.get('paths', got['why'])}")

# The other half: a directory written with a trailing slash IS a declaration.
# ASK-570's live Files line names `plugins/`, and dropping it would narrow a real
# declared span, which the gate then reads as a smaller blast radius than the
# ticket claimed.
dirs = DOR + ("- **Outcome:** x\n"
              "- **Files:** plugins/, q-system/.q-system/scripts/a.py\n")
got = plan(dirs)
if got["action"] == "skip" and "already readable" in got["why"]:
    ok("a live Files line naming `plugins/` is already readable, left alone")
else:
    bad("a Files line naming a trailing-slash directory is readable",
        f"{got['action']}: {got['why']}")

print("== two backfilled tickets actually go parallel")
# The outcome the issue asks for, end to end: two disjoint rewrites must make
# parallel_eligibility.decide say parallel, and a shared file must still say
# sequential. Without this the whole backfill could be cosmetically correct.
a = plan(ALLOWED_FILES, "ASK-A")
b = plan(FILES_PERIOD, "ASK-B")
ia = pe.item_from_payload("ASK-A", {"description": a["description"]})
ib = pe.item_from_payload("ASK-B", {"description": b["description"]})
got_ok, why = pe.decide(ia, [ib], 0, "floor ok")
if got_ok:
    ok(f"two disjoint backfilled tickets -> parallel ({why})")
else:
    bad("two disjoint backfilled tickets -> parallel", why)

shared = plan(DOR + ("- **Outcome:** x\n"
                     "- **Allowed files:** q-system/.q-system/scripts/storage-move.py\n"),
              "ASK-C")
ic = pe.item_from_payload("ASK-C", {"description": shared["description"]})
got_ok, why = pe.decide(ic, [ia], 0, "floor ok")
if not got_ok:
    ok(f"two tickets sharing a file -> sequential ({why})")
else:
    bad("two tickets sharing a file -> sequential",
        "THE DEFECT would be a backfill that makes everything look disjoint")

print("== a span the gate reads is never dropped from the line it writes")
# PR #1226 review r1, major 2. dor_files() reads repo globs, bare basenames and
# extensionless directories; this script was dropping all three. A dropped span
# makes the written line NARROWER than the ticket's own list, and the gate then
# rules parallel on two tickets that really do share a file -- a false parallel,
# which is strictly worse than the sequential it replaced.
glob_and_file = DOR + ("- **Outcome:** x\n"
                       "**Allowed files**\n\n"
                       "* q-system/.q-system/scripts/*.py\n"
                       "* q-system/.q-system/tests/test_digest.py\n")
got = plan(glob_and_file, "ASK-G")
if got["action"] == "write" and "q-system/.q-system/scripts/*.py" in got["paths"]:
    ok(f"keeps a repo glob the gate reads ({got['paths']})")
else:
    bad("keeps a repo glob the gate reads", f"{got['action']}: {got.get('paths', got['why'])}")

# The consequence, end to end: the glob really does cover ASK-H's file.
other = plan(DOR + ("- **Outcome:** x\n"
                    "- **Allowed files:** q-system/.q-system/scripts/daily-linear-digest.py\n"),
             "ASK-H")
if got["action"] == "write" and other["action"] == "write":
    ig = pe.item_from_payload("ASK-G", {"description": got["description"]})
    ih = pe.item_from_payload("ASK-H", {"description": other["description"]})
    got_ok, why = pe.decide(ih, [ig], 0, "floor ok")
    if not got_ok:
        ok(f"a ticket under the glob stays sequential ({why})")
    else:
        bad("a ticket under the glob stays sequential",
            "THE DEFECT: the dropped glob reads as a smaller blast radius than declared")
else:
    bad("both glob fixtures are write candidates",
        f"{got['action']}/{other['action']}")

# An extensionless directory that EXISTS in this repo is a real declared span.
dir_token = DOR + ("- **Outcome:** x\n"
                   "**Allowed files**\n\n"
                   "* q-system/.q-system/scripts\n"
                   "* q-system/.q-system/tests/test_digest.py\n")
got = plan(dir_token, "ASK-D")
if got["action"] == "write" and "q-system/.q-system/scripts" in got["paths"]:
    ok(f"keeps an extensionless directory that exists on disk ({got['paths']})")
else:
    bad("keeps an extensionless directory that exists on disk",
        f"{got['action']}: {got.get('paths', got['why'])}")

# A bare basename alongside real paths: dropping it narrows the line, so it goes
# IN. (A ticket whose whole list is basenames is still refused -- see above.)
mixed_basename = DOR + ("- **Outcome:** x\n"
                        "**Allowed files**\n\n"
                        "* kipi-dispatch.sh\n"
                        "* q-system/.q-system/tests/test_digest.py\n")
got = plan(mixed_basename, "ASK-M")
if got["action"] == "write" and "kipi-dispatch.sh" in got["paths"]:
    ok(f"keeps a bare basename that sits beside a real path ({got['paths']})")
else:
    bad("keeps a bare basename that sits beside a real path",
        f"{got['action']}: {got.get('paths', got['why'])}")

print("== a token it cannot place refuses the ticket, it is not dropped")
outside = DOR + ("- **Outcome:** x\n"
                 "**Allowed files**\n\n"
                 "* /Users/someone/projects/chief/roster.py\n"
                 "* q-system/.q-system/tests/test_digest.py\n")
got = plan(outside, "ASK-O")
if got["action"] == "skip" and "cannot place" in got["why"]:
    ok(f"refuses the ticket rather than writing a narrower line ({got['why']})")
else:
    bad("refuses a ticket whose list names a path outside the repo",
        f"{got['action']}: {got.get('paths', got['why'])}")

# ASK-570, live: the block names versions (`1.7.6`) beside its paths. A dotted
# token is basename-shaped, so it was placeable and would have been WRITTEN as a
# path. An extension is letters; a version is not.
versions = DOR + ("- **Outcome:** x\n"
                  "**Allowed files**\n\n"
                  "* plugins/kipi-core/.claude-plugin/plugin.json (1.7.6)\n")
got = plan(versions, "ASK-V")
if got["action"] == "skip" and "1.7.6" in got["why"]:
    ok(f"refuses rather than writing a version number as a path ({got['why']})")
else:
    bad("refuses a block whose list holds a version number",
        f"{got['action']}: {got.get('paths', got['why'])}")

# ASK-5766/5767/5768, live: a bullet linking a sibling ticket
# (`[ASK-n](https://linear.app/...)`) sits inside the Allowed-files block. A URL is
# the ONE token that provably names no repo file, so dropping it cannot narrow the
# line, and refusing on it would throw away three real backfills.
linked = DOR + ("- **Outcome:** x\n"
                "**Allowed files**\n\n"
                "* bots/learned/skills/tickets.py\n"
                "* after [ASK-5767](https://linear.app/ask-consulting/issue/ASK-5767/l4c)\n")
got = plan(linked, "ASK-L")
if got["action"] == "write" and got["paths"] == ["bots/learned/skills/tickets.py"]:
    ok(f"drops a Linear URL and keeps the path ({got['paths']})")
else:
    bad("drops a Linear URL and keeps the path",
        f"{got['action']}: {got.get('paths', got['why'])}")

print("== the nightly job runs the backfill in apply mode")
# PR #1226 review r1, major 1. com.kipi.linear-dor.plist runs
# `./kipi dor --limit 40 --apply --heartbeat` (8 until the founder ruling of
# 2026-12-21, ASK-7444, removed the nightly cap), so --apply is the THIRD argument and
# the `$1`/`$2` test in the dor branch never saw it: the scheduled sweep ran dry
# every night and still exited 0. --limit was not forwarded either, so the one
# argv shape that did pass swept the whole board.
stage = os.path.join(tempfile.mkdtemp(prefix="kipi-dor-args-"), "repo")
os.makedirs(os.path.join(stage, "q-system/.q-system/scripts"))
shutil.copy(os.path.join(SCRIPTS, "..", "..", "..", "kipi"), os.path.join(stage, "kipi"))
RECORD = os.path.join(stage, "argv.txt")
for name in ("linear-dor-drafter.py", "dor-files-backfill.py"):
    with open(os.path.join(stage, "q-system/.q-system/scripts", name), "w") as fh:
        fh.write("import sys\n"
                 f"open({RECORD!r}, 'a').write({name!r} + ' ' + ' '.join(sys.argv[1:]) + '\\n')\n")


def dor_argv(args):
    open(RECORD, "w").close()
    subprocess.run(["bash", os.path.join(stage, "kipi"), "dor"] + args,
                   capture_output=True, text=True, cwd=stage)
    rows = [l for l in open(RECORD).read().splitlines() if l.startswith("dor-files-backfill.py")]
    return rows[0].split(" ", 1)[1].strip() if rows else None


live = dor_argv(["--limit", "40", "--apply", "--heartbeat"])
if live is not None and "--apply" in live.split():
    ok(f"the plist's own argv reaches the backfill as apply ({live!r})")
else:
    bad("the plist's own argv reaches the backfill as apply",
        f"`kipi dor --limit 40 --apply --heartbeat` gave the backfill {live!r}")
if live is not None and "--limit 40" in live:
    ok("--limit is forwarded, so the sweep is bounded the same way the drafter is")
else:
    bad("--limit is forwarded", f"got {live!r}")

dry = dor_argv(["--limit", "8"])
if dry is not None and "--apply" not in dry.split():
    ok(f"a dry drafter run keeps the backfill dry ({dry!r})")
else:
    bad("a dry drafter run keeps the backfill dry", f"got {dry!r}")

print()
print(f"  {PASS} passed, {FAIL} failed")
sys.exit(0 if FAIL == 0 else 1)
