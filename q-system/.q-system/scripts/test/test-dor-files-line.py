#!/usr/bin/env python3
"""A drafted DoR declares paths the parallel lane gate can read (ASK-7125).

THE DEFECT. `parallel_eligibility.py` (RULE-2026-12-15-PARALLEL) rules a busy-repo
pick parallel only when both tickets' DoR `**Files:**` lines parse as repo-relative
paths. The drafter's prompt asked for that bullet and nothing checked the answer, so
whatever the model wrote was written to Linear and the gate read what it could.

MEASURED against the live ASK board 2026-12-15, 81 open owner:sana issues:

    readable Files line      1   (ASK-7127)
    no Definition of Ready  48
    DoR has no Files line    24
    says unknown              5
    path outside the repo     3   (`~/projects/chief/bot-review.md`)

So every busy-repo pick came out sequential and the founder's ruling ("Sequential
when we have to, and parallel, concurrent when we can") never took effect.

THE FIX this pins: the drafter judges its own Files line by calling
parallel_eligibility.dor_files() -- the same function the dispatcher asks -- so it
cannot accept a shape the gate rejects. An explicit "unknown - needs a recon pass"
still passes: that is the prompt's own sanctioned answer, and refusing it would
re-queue an unrecon'd ticket every night forever (exec_shape_reason's docstring).

Run: python3 q-system/.q-system/scripts/test/test-dor-files-line.py

REF HATCH, same as test-dor-refuses-unroutable.py. Points the suite at another copy
of the drafter so the PRE-FIX one can be watched to FAIL -- a regression case added
after its own fix has never been observed red, and an unobserved-red case asserts
nothing:

    git show origin/main:q-system/.q-system/scripts/linear-dor-drafter.py > /tmp/old.py
    KIPI_DRAFTER_UNDER_TEST=/tmp/old.py python3 test-dor-files-line.py
    python3 test-dor-files-line.py /tmp/old.py      # same thing, as an argument

The argument form exists because a sandboxed runner may refuse an inline `VAR=x cmd`
while allowing the plain command, and a red run that cannot be invoked is a red run
nobody observes.
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..")
DRAFTER = (
    (sys.argv[1] if len(sys.argv) > 1 else "")
    or os.environ.get("KIPI_DRAFTER_UNDER_TEST")
    or os.path.join(SCRIPTS, "linear-dor-drafter.py")
)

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
    # SCRIPTS first: a copy checked out of a git ref lives wherever `git show` put
    # it, and its own `sys.path.insert(parent)` then cannot find its siblings
    # (lean_call, fleet_door). Without this the ref hatch dies on an import error,
    # which reads as a red run for the wrong reason.
    sys.path.insert(0, os.path.abspath(SCRIPTS))
    sys.path.insert(0, os.path.dirname(os.path.abspath(path)))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    # Registered before exec: @dataclass resolves its own module through
    # sys.modules on Python 3.14 and raises AttributeError when it is absent.
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def body(files_line):
    """A drafted DoR body, the shape draft_one returns after its own trimming."""
    return (
        "- **Outcome:** the thing is true.\n"
        f"- **Files:** {files_line}\n"
        "- **Check:** python3 q-system/.q-system/scripts/test/test-x.py\n"
        "- **Blast radius:** skeleton only.\n"
        "- **Not doing:** the adjacent thing.\n"
        "**Energy:** Quick Win · **Time Est:** 30 min"
    )


# (label, DoR body, expect_problem)
CASES = [
    # The control. Without it every assertion below is satisfied by a
    # files_line_problem() that refuses everything.
    ("accepts two repo-relative paths",
     body("q-system/.q-system/scripts/a.py, q-system/.q-system/scripts/b.py"), False),
    ("accepts a single repo-relative path",
     body("q-system/.q-system/scripts/linear-dor-drafter.py"), False),
    ("accepts backticked repo-relative paths",
     body("`q-system/a.py`, `q-system/b.py`"), False),
    ("accepts a repo glob",
     body("q-system/.q-system/scripts/test/test-*.py"), False),
    # The measured population. Each of these shapes is on the live board today.
    ("refuses a home-relative path (3 live tickets write these)",
     body("~/projects/chief/bot-review.md"), True),
    ("refuses an absolute path",
     body("/Users/assafkipnis/projects/kipi-system/kipi-dispatch.sh"), True),
    ("refuses a URL",
     body("https://linear.app/ask-consulting/issue/ASK-7125"), True),
    ("refuses a path that escapes the repo",
     body("../chief/health.py"), True),
    ("refuses prose where the paths should be",
     body("decided by the builder from recon; the change lives in chief's repo"), True),
    # The sanctioned escape hatch. Refusing it re-queues the ticket nightly forever.
    ("accepts the explicit unknown",
     body("unknown - needs a recon pass"), False),
    ("accepts TBD, the other unknown wording prd_split reads",
     body("TBD"), False),
]


def run(mod, label):
    print(f"== drafted Files line vs the parallel gate ({label})")
    if not hasattr(mod, "files_line_problem"):
        bad("the drafter checks its drafted Files line at all",
            "THE DEFECT: linear-dor-drafter.py has no files_line_problem(); whatever "
            "the model wrote on the Files bullet was written to Linear unchecked, and "
            "parallel_eligibility.dor_files() could read 1 of 81 of the results")
        return
    for name, text, expect_problem in CASES:
        got = mod.files_line_problem(text)
        if bool(got) == expect_problem:
            ok(name)
        else:
            bad(name, f"files_line_problem returned {got!r}, expected "
                      f"{'a reason' if expect_problem else 'no problem'}")

    # A body with no Files bullet at all: the 24-ticket bucket, whose paths sit
    # under a label prd_split's _LABEL_LINE_RE does not map to `files`.
    no_files = ("- **Outcome:** the thing is true.\n"
                "- **Allowed files:** q-system/a.py\n"
                "- **Check:** python3 x.py\n"
                "**Energy:** Quick Win · **Time Est:** 30 min")
    if mod.files_line_problem(no_files):
        ok("refuses a body that labels its paths `Allowed files` (24 live tickets)")
    else:
        bad("refuses a body whose paths sit under `Allowed files`",
            "the gate's parser only reads `**Files:**`, so those paths are invisible "
            "to it and the pick comes out sequential")

    # ONE DERIVATION, NOT TWO. The drafter must be ASKING parallel_eligibility, not
    # carrying a private copy of its rules. Without this case the fix could be a
    # second parser that drifts from the gate while both sides stay green
    # (fable-escalation.md's `derivation-split` trigger).
    pe = load("pe_for_files_test", os.path.join(SCRIPTS, "parallel_eligibility.py"))
    agree = 0
    for name, text, _ in CASES:
        files, note = pe.dor_files(f"## Definition of Ready\n\n{text}\n")
        gate_reads = files is not None or note == "DoR Files line says unknown"
        if gate_reads == (not mod.files_line_problem(text)):
            agree += 1
    if agree == len(CASES):
        ok(f"the drafter's verdict matches parallel_eligibility on all {agree} cases")
    else:
        bad("the drafter's verdict matches parallel_eligibility",
            f"{agree} of {len(CASES)} agreed -- the drafter is judging the Files line "
            "by rules the dispatcher does not share")


def run_prompt(mod, label):
    """The generation half: both prompts carry the same Files wording (ASK-7125)."""
    print(f"== the prompts ask for what the gate reads ({label})")
    rule = getattr(mod, "FILES_RULE", None)
    if not rule:
        bad("FILES_RULE exists",
            "THE DEFECT: each prompt spelled the Files bullet out in its own words, so "
            "the first draft and the redraft could drift apart")
        return
    if "REPO-RELATIVE" in rule.upper():
        ok("FILES_RULE says repo-relative")
    else:
        bad("FILES_RULE says repo-relative", repr(rule[:120]))
    for attr in ("PROMPT", "REDRAFT_PROMPT"):
        text = getattr(mod, attr, "")
        if "{files_rule}" in text:
            ok(f"{attr} takes the shared Files wording")
        else:
            bad(f"{attr} takes the shared Files wording",
                f"{attr} spells the Files bullet out itself, so the two can drift")


def run_cap_ladder():
    """THE DRAFTER IS NOT THE ONLY FILER (PR #1226 review r1, minor).

    cap-ladder.py files sub-tickets on a SPLIT, and its Files line read "start from
    branch sana/ask-NNNN and the RCA's NEXT section". dor_files() mined
    `sana/ask-NNNN` from that as a declared path: it overlaps no real file, so the
    ticket read as declared-and-disjoint and went parallel against everything --
    the false parallel, not the sequential, which is the expensive direction. The
    backfill cannot repair it either; it reads as already readable and is skipped.
    """
    print("== cap-ladder.py's SPLIT DoR")
    pe = load("pe_for_cap_ladder", os.path.join(SCRIPTS, "parallel_eligibility.py"))
    ladder = load("cap_ladder_under_test", os.path.join(SCRIPTS, "cap-ladder.py"))
    dor = ladder.split_dor("ASK-1234", "finish the half the parent dropped",
                           "the parent RCA REFUTE line", "none",
                           "sana/ask-1234", 2)
    files, why = pe.dor_files(dor)
    if files is None and "unknown" in why:
        ok(f"a SPLIT DoR reads as unknown, so the pick stays sequential ({why})")
    else:
        bad("a SPLIT DoR does not declare the lane branch as a path",
            f"the gate read {files} out of it")
    if "sana/ask-1234" in dor:
        ok("the branch is still in the line for the worker's recon")
    else:
        bad("the branch survives in the line", "the split loses its only pointer")


drafter = load("dor_drafter_under_test", DRAFTER)
run(drafter, os.path.basename(DRAFTER))
run_prompt(drafter, os.path.basename(DRAFTER))
run_cap_ladder()
print()
print(f"  {PASS} passed, {FAIL} failed")
sys.exit(0 if FAIL == 0 else 1)
