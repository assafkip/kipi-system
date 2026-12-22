#!/usr/bin/env python3
"""Pairs with kipi-update.sh `arm_new_jobs` -> `install-plist.sh --missing` (ASK-1130).

THE GAP. `kipi install-jobs` installs every committed launchd template, and nothing
called it: the fleet updater did not, so a merged com.kipi.*.plist ran nowhere
until somebody knew to type the command. ASK-729 closed that gap at the installer
and left it open one level up.

What this pins, each against a scratch primary checkout with a scratch HOME and a
recording launchctl stub (a real launchctl here would bootstrap live jobs):

  1. The updater, run from the registry's skeleton, installs a committed template
     that has no job yet.
  2. It never touches a job that is already installed: the plist bytes are
     identical afterwards, and launchctl never hears its label (no bootout, so a
     running job is not killed and a live incident value is not overwritten).
  3. A paused label is not armed.
  4. From a git worktree, `--missing` REFUSES (exit 2) and the updater arms
     nothing: no plist is written and launchctl is never called.
  5. A scratch tree whose registry does not name it the skeleton arms nothing,
     which is what keeps ~15 other updater tests from arming real jobs, and
     `--missing` called DIRECTLY there refuses too (the guard lives with the
     mode, so a second caller cannot lose it).
  6. A RETIRED job is not resurrected. The fleet retires a job by renaming its
     plist to `<label>.plist.retired-<date>` and leaving the template committed,
     so "no plist on disk" does NOT mean "new job". Measured on the founder's
     machine 2026-09-23: of the 7 committed templates with no installed plist, 4
     were retired by founder directive on 2026-09-11 (morning-brief,
     morning-brief-deadman, morning-inbox, linear-daily-digest -- RULE-2026-09-11-A)
     and `--missing` as first written would have re-armed every one of them.
  7. A label declared `intent: disabled` in ~/.config/kipi/launchd-intent.json is
     not armed, even when it is absent from the pause ledger. That manifest did
     not exist on the founder's machine when this was written, which is exactly
     why case 6 and not this case is what closes the live hole.
  8. A job whose launchctl bootstrap FAILS leaves no plist behind, so the next
     run still counts it missing, retries, and reports the failure again. Without
     the rollback the failed job reads as "already installed (untouched)" from
     the second run on and the alarm is one-shot. The updater still exits 0:
     an un-armable job is not a propagation failure (case 10).
  9. A template DECLARED retired in the repo is skipped on a HOME that has never
     heard of it. Case 6's signal is a sidecar filename in ~/Library/LaunchAgents,
     which is untracked machine-local state: on a second machine, a restored HOME,
     or any instance checkout, that directory holds no sidecar and the four
     RULE-2026-09-11-A posters read as brand-new jobs again. The tracked signal is
     a `kipi-retired:` line in the committed template, read the same way
     `kipi-scope: skeleton-only` already is, and it travels with the repo.
 10. An un-armable launchd job does NOT change kipi-update.sh's exit code. The
     exit code is the PROPAGATION verdict and lessons-daily reads it as exactly
     that (`propagate FAILED` -> streak bump -> escalation ledger row -> alert ->
     exit 1). Folding arming into it turned one job that cannot bootstrap into a
     daily false alarm about the fleet sync, which had succeeded. The arming
     result is reported on its own line and by lessons-daily's own `--missing`
     call, which logs it non-fatally.

NEGATIVE SELF-TEST. `python3 <this> --source-ref origin/main` builds the
fixture from the pre-change scripts; case 1 goes RED there, which is the proof
the check can fail.

Run: python3 q-system/.q-system/scripts/test/test-updater-arms-new-jobs.py
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SOURCE_REF = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "--source-ref" else ""
FILES = (
    "kipi-update.sh",
    "q-system/.q-system/scripts/install-plist.sh",
    "q-system/.q-system/scripts/launchd-health-check.py",
    # --missing resolves intent through this module's resolve_intent(), the one
    # reader that merges the intent manifest with both pause ledgers. Asserted
    # here so a fixture missing it fails loudly instead of producing a RED that
    # is about the fixture.
    "q-system/.q-system/scripts/launchd-intent-verify.py",
)
# Every mkdtemp tree this run created, removed in main()'s finally. Two full tree
# copies plus their tarballs is ~170 MB per pass and ~8 passes under --mutants;
# a test that leaks that much gets run less often, which is the real cost.
WORKDIRS = []


def workdir(prefix):
    path = Path(tempfile.mkdtemp(prefix=prefix))
    WORKDIRS.append(path)
    return path


def clean_workdirs():
    while WORKDIRS:
        shutil.rmtree(WORKDIRS.pop(), ignore_errors=True)
TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>{label}</string>
<key>ProgramArguments</key><array><string>__KIPI_REPO__/run.sh</string></array>
</dict></plist>
"""
# What an installed job looks like when it points at the primary checkout. The
# test proves these bytes survive the update unchanged.
LIVE_OLD = TEMPLATE.replace("__KIPI_REPO__", "/the/primary/checkout").format(label="com.kipi.old")
# A template that declares its own retirement, in the committed tree rather than
# in a HOME. Case 9: this is the only retirement signal that survives a second
# machine, and it is the marker install-plist.sh reads.
DECLARED_RETIRED = TEMPLATE.replace(
    "<plist version",
    "<!-- kipi-retired: 2026-09-11 RULE-2026-09-11-A (fixture) -->\n<plist version")
# The labels the founder retired by directive on 2026-09-11. This list has no
# other machine-readable home in the repo -- the sidecars live in an untracked
# HOME -- so case 9b asserts each of their committed templates carries the marker.
RETIRED_BY_DIRECTIVE = (
    "com.kipi.morning-brief",
    "com.kipi.morning-brief-deadman",
    "com.kipi.morning-inbox",
    "com.kipi.linear-daily-digest",
)

FAILS = []
_MODULES = {}


def _load(rel, name):
    """Import a repo script by path, once per run (they are not importable by name)."""
    if name not in _MODULES:
        spec = importlib.util.spec_from_file_location(name, REPO / rel)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MODULES[name] = mod
    return _MODULES[name]


def fleet_health():
    return _load("q-system/.q-system/scripts/fleet-health-daily.py", "fh_for_arm_new_jobs")


def intent_verify():
    return _load("q-system/.q-system/scripts/launchd-intent-verify.py", "iv_for_arm_new_jobs")


def check(name, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"  (got {got!r}, want {want!r})"))
    if not ok:
        FAILS.append(name)


def git(args, cwd):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=120)


def stage_tree(sk):
    """The whole tracked tree, not a hand-picked file list.

    The first version copied three files and the updater aborted before its loop
    on a missing fail-closed gate, so the RED it produced was about the fixture,
    not the gap. The updater's own preconditions decide what it needs; the test
    does not get to restate them.
    """
    sk.mkdir(parents=True)
    if SOURCE_REF:
        arch = subprocess.run(["git", "archive", SOURCE_REF], cwd=str(REPO), capture_output=True, timeout=300)
        subprocess.run(["tar", "-x", "-C", str(sk)], input=arch.stdout, capture_output=True, timeout=300)
        return
    files = [f for f in git(["ls-files", "-z"], REPO).stdout.split("\0") if f and (REPO / f).exists()]
    listing = sk.parent / "tracked.txt"
    listing.write_text("\n".join(files))
    tarball = sk.parent / "tree.tar"
    subprocess.run(["tar", "-cf", str(tarball), "-T", str(listing)], cwd=str(REPO), capture_output=True, timeout=300)
    subprocess.run(["tar", "-xf", str(tarball)], cwd=str(sk), capture_output=True, timeout=300)


def build_skeleton(work, name_it_skeleton):
    sk = work / "skeleton"
    stage_tree(sk)
    for rel in FILES:
        if not (sk / rel).is_file():
            raise SystemExit(f"fixture is missing {rel}")
    scripts = sk / "q-system/.q-system/scripts"
    for label in ("com.kipi.old", "com.kipi.new", "com.kipi.paused",
                  "com.kipi.retired", "com.kipi.declined", "com.kipi.willfail"):
        (scripts / f"{label}.plist").write_text(TEMPLATE.format(label=label))
    # case 9: retirement declared IN THE TREE. scratch_home() deliberately writes
    # no sidecar for this label, so the sidecar check cannot be what skips it.
    (scripts / "com.kipi.declared-retired.plist").write_text(
        DECLARED_RETIRED.format(label="com.kipi.declared-retired"))
    # ONE REAL INSTANCE, NOT AN EMPTY LIST. Main's replica-divergence preflight
    # (ASK-1934, #460) aborts the updater when the registry resolves no instance
    # roots, so `"instances": []` turned 12 checks red on a fixture problem, not
    # on the arming code (2026-10-21, after merging main). Same shape as
    # test-kipi-update-build-artifacts.sh: a committed subtree instance with no
    # plugins/, which the divergence gate disarms on and says so.
    inst = work / "inst"
    (inst / "q-system").mkdir(parents=True, exist_ok=True)
    (inst / ".claude").mkdir(parents=True, exist_ok=True)
    (inst / "q-system" / "tracked.md").write_text("old\n")
    git(["init", "-q"], inst)
    git(["add", "-A", "-f"], inst)
    git(["-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q", "-m", "inst"], inst)
    instances = json.dumps([{"name": "testinst", "path": str(inst.resolve()),
                             "subtree_prefix": "q-system", "type": "subtree"}])
    registry = '{"instances": %s}' % instances
    if name_it_skeleton:
        registry = '{"skeleton": {"path": "%s"}, "instances": %s}' % (sk.resolve(), instances)
    (sk / "instance-registry.json").write_text(registry)
    git(["init", "-q"], sk)
    git(["add", "-A"], sk)
    git(["-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q", "-m", "fixture"], sk)
    return sk


def scratch_home(work):
    home = work / "home"
    agents = home / "Library" / "LaunchAgents"
    agents.mkdir(parents=True)
    (agents / "com.kipi.old.plist").write_text(LIVE_OLD)
    # A RETIRED job, in the shape the fleet actually retires one: the plist
    # renamed out of the way, the template left committed. Six of these sit in
    # the founder's LaunchAgents from two separate retirement events.
    (agents / "com.kipi.retired.plist.retired-2026-09-11").write_text(
        TEMPLATE.replace("__KIPI_REPO__", "/the/primary/checkout").format(label="com.kipi.retired"))
    (home / ".config" / "kipi").mkdir(parents=True)
    (home / ".config" / "kipi" / "launchd-paused.txt").write_text("com.kipi.paused  # paused on purpose\n")
    # Declared disabled in the manifest and ABSENT from the ledger above, so this
    # row is only seen by a reader that opens the manifest.
    (home / ".config" / "kipi" / "launchd-intent.json").write_text(
        '{"jobs": [{"label": "com.kipi.declined", "intent": "disabled", "reason": "fixture"}]}\n')
    return home, agents


def env_for(work, home, fail_bootstrap_for=""):
    """A recording launchctl stub. `fail_bootstrap_for` makes bootstrap of ONE
    label exit 1, which is how case 8 reaches the failed-install branch without a
    real launchd."""
    log = work / "launchctl.log"
    stub = work / "launchctl-stub"
    fail = ""
    if fail_bootstrap_for:
        fail = (f'if [ "$1" = "bootstrap" ] && [[ "$*" == *"{fail_bootstrap_for}"* ]]; then\n'
                f'  echo "Bootstrap failed: 5: Input/output error" >&2\n  exit 1\nfi\n')
    stub.write_text(f'#!/bin/bash\necho "$*" >> "{log}"\n{fail}exit 0\n')
    stub.chmod(0o755)
    env = dict(os.environ)
    env["HOME"] = str(home)
    # The scratch HOME carries the git identity a real HOME has. Without one the
    # updater's instance commit ran on whatever the host could guess: macOS
    # guesses from the account, the ubuntu runner's name is empty and git refuses
    # ("fatal: empty ident name"), so every updater run exited 1 in CI and 0 on a
    # Mac (validate run 39650328885). A file in HOME, not GIT_AUTHOR_* env: that
    # is where the updater reads it in production.
    gitconfig = home / ".gitconfig"
    if not gitconfig.exists():
        gitconfig.write_text("[user]\n\tname = kipi fixture\n\temail = fixture@example.invalid\n")
    env["KIPI_LAUNCHCTL"] = str(stub)
    return env, log


def run_updater(checkout, env):
    return subprocess.run(["bash", str(checkout / "kipi-update.sh")], cwd=str(checkout),
                          capture_output=True, text=True, timeout=300, env=env)


def explain_exit(label, proc):
    """A non-zero updater names its cause on STDERR, one line per run.

    capability-gate.py keeps only the last 20 lines of stdout+stderr. Validate run
    39642449905 (Linux) showed three updater exit-code FAILs that pass on macOS, and
    the stdout dumps that would have named the cause were cut off above the tail.
    stderr is appended after stdout, so this line is the one CI keeps.
    """
    if proc.returncode == 0:
        return
    lines = (proc.stdout + proc.stderr).splitlines()
    keys = ("capability gate", "ERROR", "Failed:", "RED", "abort", "ABORT", "refus",
            "MISSING", "Traceback", "rror:")
    hits = [l.strip()[:140] for l in lines if any(k in l for k in keys)][-6:]
    last = [l.strip()[:140] for l in lines[-2:]]
    print(f"[{label}] updater rc={proc.returncode}: " + " | ".join(hits + ["last:"] + last),
          file=sys.stderr)


def calls(log):
    return log.read_text() if log.exists() else ""


def case_updater_arms_only_the_missing_job():
    print("case 1-3, 6-7: updater from the registry skeleton")
    work = workdir("arm-new-jobs-")
    sk = build_skeleton(work, name_it_skeleton=True)
    home, agents = scratch_home(work)
    env, log = env_for(work, home)
    proc = run_updater(sk, env)
    if proc.returncode != 0:
        print(proc.stdout[-2000:], proc.stderr[-2000:], sep="\n")
    explain_exit("case 1", proc)
    check("updater exits 0", proc.returncode, 0)
    new = agents / "com.kipi.new.plist"
    check("newly committed job is installed", new.is_file(), True)
    # Either spelling of the scratch path: on macOS /var is a symlink to
    # /private/var, and the installer renders the path it was invoked through.
    rendered = new.read_text() if new.is_file() else ""
    check("installed job points at the skeleton",
          f"{sk}/run.sh" in rendered or f"{sk.resolve()}/run.sh" in rendered, True)
    check("already-installed job's plist is byte-identical", (agents / "com.kipi.old.plist").read_text(), LIVE_OLD)
    check("launchctl never hears the installed label", "com.kipi.old" in calls(log), False)
    check("paused job is not armed", (agents / "com.kipi.paused.plist").exists(), False)
    check("per-job report names the new job", "installed com.kipi.new" in proc.stdout, True)
    # case 6: a retired job stays retired. The plist is the assertion that matters;
    # the launchctl line is the one that would actually restart the job.
    check("retired job is not resurrected", (agents / "com.kipi.retired.plist").exists(), False)
    check("launchctl never hears the retired label", "com.kipi.retired" in calls(log), False)
    check("the retired skip is reported", "skipped (retired): com.kipi.retired" in proc.stdout, True)
    # case 7: declared disabled in the manifest, absent from the ledger.
    check("manifest-disabled job is not armed", (agents / "com.kipi.declined.plist").exists(), False)
    check("the disabled skip is reported", "skipped (disabled): com.kipi.declined" in proc.stdout, True)
    # case 9: retirement declared in the COMMITTED TEMPLATE, with no sidecar in
    # this HOME. This is the path that protects a second machine, a restored HOME,
    # and every instance checkout -- none of which carry the founder's sidecars.
    check("declared-retired job is not armed",
          (agents / "com.kipi.declared-retired.plist").exists(), False)
    check("launchctl never hears the declared-retired label",
          "com.kipi.declared-retired" in calls(log), False)
    check("the declared-retired skip is reported",
          "skipped (retired, declared): com.kipi.declared-retired" in proc.stdout, True)
    # The skip must be the MARKER, not a stray sidecar the fixture wrote by accident.
    check("no sidecar exists for the declared-retired label",
          sorted(p.name for p in agents.glob("com.kipi.declared-retired.plist.retired*")), [])
    return sk, work


def case_directive_labels_declare_themselves():
    """case 9b: the four RULE-2026-09-11-A templates carry the marker IN THE REPO.

    Case 9 proves the mechanism against a fixture. This proves the mechanism is
    pointed at the jobs it exists for. Without it the marker is a feature nothing
    uses and the founder's four retired posters still re-arm on a fresh HOME.
    """
    print("case 9b: the retired-by-directive templates in this repo")
    for label in RETIRED_BY_DIRECTIVE:
        matches = [p for p in REPO.rglob(f"{label}.plist") if ".git" not in p.parts]
        check(f"{label} has exactly one committed template", len(matches), 1)
        if len(matches) != 1:
            continue
        check(f"{label} declares kipi-retired:", "kipi-retired:" in matches[0].read_text(), True)


def case_never_installed_detector_reads_the_declaration():
    """case 11: fleet-health's never-installed detector honours `kipi-retired:` too.

    A DECLARATION IS ONLY WORTH ITS CONSUMERS. `never_installed_findings` files a
    Linear issue for every committed template with no plist in ~/Library/LaunchAgents,
    and its remediation line is `install-plist.sh <label>` -- the SINGLE-LABEL mode,
    which skips the retirement guard on purpose because bringing one job back is a
    deliberate act. So for the four RULE-2026-09-11-A posters the detector filed a
    permanent issue (the daily run reopens it forever) whose one instruction was to
    undo the founder's directive. Cases 9/9b stop the bulk installer; this stops the
    watchdog that asks a human to run the installer by hand.

    Both sides read the marker from one owner (`launchd_intent_verify.RETIRED_MARKER`),
    so the string cannot drift between the detector and install-plist.sh; the
    divergence check is `case_retirement_marker_has_one_owner` below.
    """
    print("case 11: never_installed_findings vs a declared-retired template")
    work = workdir("arm-new-jobs-neverinstalled-")
    templates = work / "templates"
    templates.mkdir(parents=True)
    agents = work / "agents"
    agents.mkdir(parents=True)
    (templates / "com.kipi.new.plist").write_text(TEMPLATE.format(label="com.kipi.new"))
    (templates / "com.kipi.declared-retired.plist").write_text(
        DECLARED_RETIRED.format(label="com.kipi.declared-retired"))
    found = sorted(f["subject"] for f in fleet_health().never_installed_findings(
        template_dir=templates, launch_agents=agents, paused_labels=set()))
    check("a declared-retired template files no never-installed finding",
          found, ["com.kipi.new"])
    # And against the real templates, on a HOME that has installed nothing: the
    # fixture proves the mechanism, this proves it is pointed at the four jobs.
    real = sorted(f["subject"] for f in fleet_health().never_installed_findings(
        launch_agents=agents, paused_labels=set()))
    check("none of the directive-retired labels is filed",
          sorted(set(real) & set(RETIRED_BY_DIRECTIVE)), [])


def case_retirement_marker_has_one_owner():
    """case 11b: install-plist.sh greps the marker the Python reader defines.

    install-plist.sh is bash and cannot import the constant, so the second-best
    guard applies: a divergence check that goes RED when the two stop matching,
    rather than two copies that agree on the day they are written and quietly
    disagree later. The floor matters -- an empty parse would make this a no-op
    that reads as green -- so the extracted literal is asserted non-empty first.
    """
    print("case 11b: one owner for the kipi-retired: marker")
    marker = intent_verify().RETIRED_MARKER
    check("the marker constant is non-empty", bool(marker), True)
    installer = (REPO / "q-system/.q-system/scripts/install-plist.sh").read_text()
    literals = re.findall(r'grep -q "([^"]*retired[^"]*)" "\$_p"', installer)
    check("install-plist.sh greps exactly one retirement literal", len(literals), 1)
    if literals:
        check("install-plist.sh's literal is the owner's marker", literals[0], marker)


def case_failed_bootstrap_rolls_back(build=None):
    print("case 8: a job whose bootstrap fails")
    build = build or build_skeleton
    work = workdir("arm-new-jobs-failboot-")
    sk = build(work, True)
    home, agents = scratch_home(work)
    env, log = env_for(work, home, fail_bootstrap_for="com.kipi.willfail")
    first = run_updater(sk, env)
    # case 10: the exit code is the PROPAGATION verdict, and this sync propagated
    # fine. lessons-daily turns a non-zero kipi-update.sh into "propagate FAILED",
    # bumps the streak, appends an escalation ledger row, alerts and exits 1 --
    # every day, because the rollback above makes the failed job retry every run.
    if first.returncode != 0:
        print(first.stdout[-2000:], first.stderr[-2000:], sep="\n")
    explain_exit("case 8 run 1", first)
    check("an un-armable job does not fail the propagation", first.returncode, 0)
    check("the summary names the job", "LAUNCHD JOBS NOT ARMED" in first.stdout
          and "com.kipi.willfail" in first.stdout, True)
    check("the failed job leaves no plist behind", (agents / "com.kipi.willfail.plist").exists(), False)
    check("the healthy job still armed", (agents / "com.kipi.new.plist").is_file(), True)
    # The point of the rollback: the SECOND run must see it as missing again and
    # report the failure again, instead of counting it already-installed.
    second = run_updater(sk, env)
    check("the second run retries and reports again", "com.kipi.willfail" in second.stdout
          and "LAUNCHD JOBS NOT ARMED" in second.stdout, True)
    explain_exit("case 8 run 2", second)
    check("the second run also keeps exit 0", second.returncode, 0)


def case_worktree_refuses(sk, work):
    print("case 4: from a git worktree")
    wt = work / "a-worktree"
    git(["worktree", "add", "-q", "--detach", str(wt)], sk)
    home = work / "home-wt"
    (home / "Library" / "LaunchAgents").mkdir(parents=True)
    (home / "Library" / "LaunchAgents" / "com.kipi.old.plist").write_text(LIVE_OLD)
    env, log = env_for(work / "a-worktree", home)
    direct = subprocess.run(["bash", str(wt / "q-system/.q-system/scripts/install-plist.sh"), "--missing"],
                            capture_output=True, text=True, timeout=120, env=env)
    # The message, not only the code: an installer that does not know --missing
    # also exits 2 ("no committed plist template for label"), which is a pass for
    # the wrong reason.
    check("install-plist.sh --missing refuses with exit 2", direct.returncode, 2)
    check("the refusal is the worktree refusal", "REFUSED: --missing only runs from the primary checkout" in direct.stderr, True)
    run_updater(wt, env)
    listing = sorted(p.name for p in (home / "Library" / "LaunchAgents").iterdir())
    check("no plist written from the worktree", listing, ["com.kipi.old.plist"])
    check("installed job untouched from the worktree",
          (home / "Library" / "LaunchAgents" / "com.kipi.old.plist").read_text(), LIVE_OLD)
    check("launchctl never called from the worktree", calls(log), "")


def case_unnamed_scratch_tree_arms_nothing():
    print("case 5: scratch tree the registry does not name")
    work = workdir("arm-new-jobs-unnamed-")
    sk = build_skeleton(work, name_it_skeleton=False)
    home, agents = scratch_home(work)
    env, log = env_for(work, home)
    run_updater(sk, env)
    check("no job armed from an unnamed tree", (agents / "com.kipi.new.plist").exists(), False)
    check("launchctl never called from an unnamed tree", calls(log), "")
    # The guard travels WITH the mode, not only with the updater. lessons-daily
    # calls --missing directly on a nothing-published day, so a second caller must
    # not be able to lose the skeleton check by not knowing about it.
    direct = subprocess.run(["bash", str(sk / "q-system/.q-system/scripts/install-plist.sh"), "--missing"],
                            capture_output=True, text=True, timeout=120, env=env)
    check("--missing refuses outside the registry skeleton", direct.returncode, 2)
    check("the refusal names the skeleton", "REFUSED: --missing only runs from the registry skeleton"
          in direct.stderr, True)
    check("still nothing armed after the direct call", (agents / "com.kipi.new.plist").exists(), False)


# Each guard, broken in the FIXTURE COPY (never the repo file), must turn the
# suite red. A guard no mutant can reach is decoration.
# One entry per DECISION POINT. Two entries were once aimed at the same line --
# "paused-skip removed" anchored on `grep -qxF "$_label"`, which after the paused
# and manifest sets were merged into `$_disabled` is the SAME line
# "disabled-skip removed" rewrites, to the same value. Eight declared mutants
# covered seven guards and the count read as coverage it did not have. The
# uniqueness assertion in run_mutants() is what stops that recurring, because a
# duplicate found by reading is a duplicate found by luck.
MUTANTS = (
    ("installed-skip removed", "q-system/.q-system/scripts/install-plist.sh",
     'if [ -e "$HOME/Library/LaunchAgents/$_label.plist" ]; then', "if false; then"),
    ("declared-retired skip removed", "q-system/.q-system/scripts/install-plist.sh",
     'if grep -q "kipi-retired:" "$_p"; then', "if false; then"),
    ("updater never arms", "kipi-update.sh", "\narm_new_jobs\n", "\ntrue\n"),
    ("skeleton check dropped", "kipi-update.sh",
     'if [ -z "$skeleton" ] || [ "$here" != "$skeleton" ]; then', "if false; then"),
    ("retired-skip removed", "q-system/.q-system/scripts/install-plist.sh",
     'if compgen -G "$HOME/Library/LaunchAgents/$_label.plist.retired*" >/dev/null; then',
     "if false; then"),
    ("disabled-skip removed", "q-system/.q-system/scripts/install-plist.sh",
     'if printf \'%s\\n\' "$_disabled" | grep -qxF "$_label"; then',
     'if printf \'%s\\n\' "$_disabled" | grep -qxF "no-such-label"; then'),
    ("failed-install rollback removed", "q-system/.q-system/scripts/install-plist.sh",
     'if [ "$MODE" = "--missing" ]; then rm -f "$HOME/Library/LaunchAgents/$_label.plist"; fi',
     "true"),
    ("--missing skeleton refusal removed", "q-system/.q-system/scripts/install-plist.sh",
     'if [ "$MODE" = "--missing" ] && [ "$(cd "$KIPI_REPO" && pwd -P)" != "$_skeleton" ]; then',
     "if false; then"),
    # The exit expression is a DECISION POINT of its own: round 3 removed arming
    # from it (an un-armable job is not a propagation failure) and the removal
    # shipped with nothing that would notice it coming back. Folding JOBS_NOT_ARMED
    # back in is exactly the regression, and case 8/10 is what kills it.
    ("arming folded back into the exit code", "kipi-update.sh",
     '[ "$FAIL" -eq 0 ] && [ -z "${GATE_FAIL:-}" ] && exit 0 || exit 1',
     '[ "$FAIL" -eq 0 ] && [ -z "${GATE_FAIL:-}" ] && [ -z "${JOBS_NOT_ARMED:-}" ] && exit 0 || exit 1'),
)


def assert_mutant_anchors_are_distinct():
    """Each mutant must break a DIFFERENT decision point, and hit it exactly once.

    `text.replace(old, new, 1)` rewrites the first match, so two entries sharing an
    anchor silently test one guard twice, and an anchor matching two places tests a
    line the name does not claim. Both are how a mutant count stops meaning coverage.
    """
    seen = {}
    for name, rel, old, _new in MUTANTS:
        if old in seen:
            raise SystemExit(f"mutant {name!r} shares its anchor with {seen[old]!r}: {old!r}")
        seen[old] = name
        hits = (REPO / rel).read_text().count(old)
        if hits != 1:
            raise SystemExit(f"mutant {name!r} anchor occurs {hits} times in {rel}: {old!r}")


def run_mutants():
    global build_skeleton
    assert_mutant_anchors_are_distinct()
    real_build = build_skeleton
    survivors = []
    for name, rel, old, new in MUTANTS:
        def mutated(work, name_it_skeleton, rel=rel, old=old, new=new):
            sk = real_build(work, name_it_skeleton)
            text = (sk / rel).read_text()
            if old not in text:
                raise SystemExit(f"mutant anchor not found in {rel}: {old!r}")
            (sk / rel).write_text(text.replace(old, new, 1))
            return sk
        build_skeleton = mutated
        FAILS.clear()
        print(f"== mutant: {name}")
        try:
            sk, work = case_updater_arms_only_the_missing_job()
            case_worktree_refuses(sk, work)
            case_unnamed_scratch_tree_arms_nothing()
            case_failed_bootstrap_rolls_back(mutated)
        finally:
            clean_workdirs()
        killed = bool(FAILS)
        print(f"== mutant {name}: {'KILLED' if killed else 'SURVIVED'}")
        if not killed:
            survivors.append(name)
    build_skeleton = real_build
    print(f"mutants: {len(MUTANTS) - len(survivors)}/{len(MUTANTS)} killed")
    return 1 if survivors else 0


def _exit_on_signal(signum, _frame):
    raise SystemExit(128 + signum)


def main():
    # A runner's timeout sends SIGTERM, and Python's default SIGTERM ends the
    # process without running finally: a killed pass left a 118 MB tree in the
    # temp folder (12 of them on 2026-12-22, 160 to 210 MB each). Raising
    # SystemExit turns the signal into a normal unwind, so clean_workdirs runs.
    import signal
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _exit_on_signal)
    if "--mutants" in sys.argv:
        try:
            return run_mutants()
        finally:
            clean_workdirs()
    print(f"test-updater-arms-new-jobs.py (source: {SOURCE_REF or 'working tree'})")
    # Runs on the plain pass too, not only under --mutants: a duplicated anchor is
    # a defect in this file, and a check nobody runs by default is not a check.
    # Skipped against a --source-ref fixture, where the anchors describe THIS
    # working tree and an older ref legitimately does not carry them.
    if not SOURCE_REF:
        assert_mutant_anchors_are_distinct()
    try:
        sk, work = case_updater_arms_only_the_missing_job()
        case_worktree_refuses(sk, work)
        case_unnamed_scratch_tree_arms_nothing()
        case_failed_bootstrap_rolls_back()
        case_directive_labels_declare_themselves()
        case_never_installed_detector_reads_the_declaration()
        case_retirement_marker_has_one_owner()
    finally:
        clean_workdirs()
    if FAILS:
        print(f"test-updater-arms-new-jobs.py: FAIL ({len(FAILS)})")
        return 1
    print("test-updater-arms-new-jobs.py: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
