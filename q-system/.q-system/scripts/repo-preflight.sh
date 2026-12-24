#!/usr/bin/env bash
# Decide whether an autonomous dispatcher may ENTER a repo. Exit 0 = may enter.
# Any non-zero = refuse, with every failed check named on stdout.
#
# Usage: repo-preflight.sh <repo-path> <expected-remote>
#
# WHY THIS EXISTS (finding-8, a BLOCKER on prd-terminal-state-redrive-2026-08-01)
# ------------------------------------------------------------------------------
# One dispatch job exists fleet-wide, bound to the kipi-system checkout, so 18
# ready owner:sana issues across 14 projects are skipped as out-of-repo every
# cycle. The fix -- let the dispatcher iterate the registry -- aims an unattended
# loop that runs agents, pushes branches and arms auto-merge at client_d,
# client_c and client_b, which are CLIENT repos.
#
# Codex reviewed the first design and called opt-in plus a project filter
# inadequate protection. That is the correct call and it is worth stating why,
# because the two look similar: opt-in records which repos a human MEANT to allow,
# once, at registry-edit time. It says nothing about whether entering one is safe
# NOW -- whether the hooks there are current, whether main is protected,
# whether somebody has uncommitted work in the tree this minute. Consent is not a
# safety check. This script is the safety check.
#
# FAIL CLOSED. THIS IS THE OPPOSITE POSTURE FROM stale_check().
# stale_check() in kipi-dispatch.sh deliberately fails OPEN: a failed git fetch
# logs and proceeds, because a network blip must not wedge the whole loop. That is
# right for a check on our OWN checkout. It is wrong here. "I could not determine
# whether main is protected" is not permission to push to a client's repo. Every
# unanswerable question in this file refuses. Two different safe directions, chosen
# per blast radius, and mixing them up is how a gate quietly becomes a filter.
#
# NO BYPASS SURFACE, BY CONSTRUCTION. There is no --force, no KIPI_SKIP_*, and no
# registry field that exempts a repo. `gh` is taken from PATH rather than from an
# override variable specifically so that no documented knob exists to aim the
# credential and branch-protection checks at /bin/true. A skippable safety gate on
# a client repo is worse than no gate, because it reads as protection to everyone
# downstream of it.
set -uo pipefail

REPO_PATH="${1:-}"
EXPECTED_REMOTE="${2:-}"

# The skeleton this script SHIPPED FROM, derived from the script's own location
# rather than from $PWD or an env var. The hooks check compares a target's
# settings against this one's template, so the reference has to follow the code;
# a $PWD-derived root would compare a repo against itself whenever the caller
# happened to be standing in it.
SKELETON="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"

FAILED=0
refuse() { FAILED=1; printf 'FAIL %s: %s\n' "$1" "$2"; }

[ -n "$REPO_PATH" ] || { printf 'FAIL usage: repo-preflight.sh <repo-path> <expected-remote>\n'; exit 2; }
[ -d "$REPO_PATH" ] || { printf 'FAIL repo-path: %s is not a directory\n' "$REPO_PATH"; exit 1; }

# --- 0. client engagement repo: REVERSED (RULE-2026-10-30-A) --------------
# This check used to refuse any path under an engagement root, and the root
# itself, even when the registry row said dispatch.enabled: true. It enforced
# the founder decision of 2026-08-13, verbatim: "no. unattended agents should
# not reach a client repo."
#
# SUPERSEDED. Founder, 2026-10-30, verbatim (RULE-2026-10-30-A, recorded in
# q-system/canonical/decisions.md): "If consulting tickets and client project
# tickets are not in the worker, they will never get done. I want to change the
# ruling that they stay out. The unattended agent should and can reach client
# repos to work on the tickets. That's the ruling from now on."
#
# Why it was reversed: the refusal held, and the tickets in those projects then
# sat with nobody to work them. A gate that guarantees work never gets done is
# not protecting the client, it is the reason the client work is late.
#
# WHAT STILL PROTECTS CLIENT WORK is every check below, and none of them is part
# of the reversal: the kill switch, hook parity, the pinned remote, a git repo,
# credentials and branch protection. A client repo enters only when it passes all
# of them, the same bar as any other repo. Opt-in is still per row
# (dispatch.enabled, read by kipi-dispatch.sh), so no repo is reached that nobody
# switched on.
#
# NOT AN ENV VAR, NOT A REGISTRY FIELD, in either direction. Restoring the
# refusal is a founder ruling and a code change in the open, never a knob.

# --- 1. kill-switch -------------------------------------------------------
# Checked FIRST and short-circuits everything, including the network calls. A
# founder or a client dropping this file is saying "stay out of here", and the
# correct response to that is to stop, not to finish auditing the repo first. One
# `touch` halts dispatch into a repo with no code change, no registry edit and no
# deploy -- which is the property you want at 2am.
#
# THE PACER'S OWN MARKER IS NOT THAT SWITCH (ASK-7394). usage-pacer.py writes
# this same file with a first line starting "PACER usage pause" when the Claude
# plan hits its weekly cap. That is a plan-billing decision, not a human's "stay
# out", and Bedrock builds do not spend the plan. It is therefore NOT a
# kill-switch: this script runs every check below, and kipi-dispatch.sh's
# pick_list applies the route gate before this script is called (a pacer-paused
# repo on a Claude route never reaches here). Any other content, including an
# empty file, is still the kill switch and short-circuits exactly as before.
if [ -f "$REPO_PATH/.kipi-no-dispatch" ]; then
  PACER_MARK="PACER usage pause"
  PACER_SWITCH=1
  IFS= read -r PACER_FIRST < "$REPO_PATH/.kipi-no-dispatch" || true
  case "$PACER_FIRST" in
    "$PACER_MARK"*) PACER_SWITCH=0 ;;
  esac
  if [ "$PACER_SWITCH" -eq 0 ]; then
    printf 'PACER PAUSE: %s/.kipi-no-dispatch is the pacer'"'"'s usage pause, not a kill switch; the dispatcher gates it on the model route\n' "$REPO_PATH"
  else
    # THE LINE NAMES ITS SOURCE (ASK-7759). From 10:51 PM PT 12-20 to 1:07 AM
    # 12-21 this file sat in all 9 non-home repos (225 refusal lines) and nothing
    # recorded who set it: the pacer, the only writer in this repo, logged RUN at
    # 29 to 31 percent with 0 switches. So the refusal now carries the file's
    # first line and its modified time, the two facts that trace a writer. What
    # the switch DOES is unchanged: still one FAIL line, still exit 1.
    KS_FIRST="$(printf '%s' "${PACER_FIRST:-}" | tr -d '\000-\037' | cut -c1-120)"
    KS_WHEN="$(date -u -r "$REPO_PATH/.kipi-no-dispatch" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || echo unknown)"
    printf 'FAIL kill-switch: %s/.kipi-no-dispatch is present, this repo is off limits; first line %s, modified %s\n' \
      "$REPO_PATH" "$([ -n "$KS_FIRST" ] && printf '"%s"' "$KS_FIRST" || printf '(empty)')" "$KS_WHEN"
    exit 1
  fi
fi

# --- 2. control-code: RETIRED (ASK-3526) ---------------------------------
# This check hashed the TARGET's copy of linear-worker.sh against the skeleton's
# and refused on any difference. Its premise was "the dispatcher would run the
# worker copy that lives in the target repo". That premise is false, measured
# 2026-10-30:
#   - kipi-dispatch.sh passes `--repo $TARGET_PATH` and runs `./kipi work` from
#     the PINNED skeleton checkout, and kipi's `work` verb runs the skeleton's own
#     linear-worker.sh. converge.sh calls the skeleton's copy too.
#   - No LaunchAgent runs an instance's copy; com.kipi.dispatch is the only one.
#   - The worker only fetches and cuts a worktree in the target. Its control code
#     stays on $SKEL (see the TARGET_REPO / SKEL split in linear-worker.sh).
# So the check hashed a file that never executes. Every skeleton worker change
# then darkened every dispatched repo until someone hand-propagated a copy: one
# repo went dark the same hour a worker change merged (2026-10-25) and stayed
# dark, another had been refused on it for weeks. That is a gate refusing on a
# fact that cannot hurt anyone.
#
# WHAT HOLDS AND WHAT DOES NOT. The LOOP's control code (worker, converge,
# review, the scripts the prompt names) is the pinned skeleton, which tracks the
# reviewed main branch. The HOOK scripts an agent session fires are a different
# matter: they resolve from $CLAUDE_PROJECT_DIR, the target's own tree, and check
# 3 proves they are present, not current. This hash never covered them either
# (it read one file), so retiring it loses nothing there; content parity for
# hook scripts is tracked as ASK-3539 (PR #574 review). The one place the agent did run
# a target copy (the rework prompt calling linear-sync.py by a cwd-relative path)
# is anchored on $SKEL in the same change, and test-repo-preflight.sh case 12
# fails if a cwd-relative control script comes back. If a future change makes
# the dispatcher execute anything FROM the target repo, the right gate is on that
# file, at that call site, not this hash.
#
# The number 2 stays unused so "check 3", "check 5" in comments and logs across
# the tree keep meaning what they meant.

# --- 3. hooks -------------------------------------------------------------
# The enforcement layer is hooks, not prose (the repo's own rule: a prompt cannot
# enforce behaviour). A repo missing a hook EVENT the skeleton wires is running an
# agent with fewer blocking guards than the machine dispatching into it.
#
# Compared against the SKELETON'S OWN settings rather than a hand-written list of
# event names, for the same reason Piece B enumerates exits from source: a hand
# list cannot notice the day a seventh event class is added.
#
# THE REFERENCE IS settings-template.json, NOT THE SKELETON'S RUNTIME settings.json
# (ASK-755). Those two files are not the same claim. `kipi update` builds every
# instance's settings.json from the TEMPLATE; the skeleton's own runtime file is
# what the skeleton runs on itself, and it deliberately carries hooks that must
# never ship -- settings-template-sync-check.py is SKELETON_ONLY by its own
# design, because it compares the two settings files and an instance has no
# template to compare against.
#
# Measured 2026-08-14, both opted-in repos: against the runtime file each was
# "missing" exactly settings-template-sync-check.py, and against the template each
# was at FULL parity. So this check was unsatisfiable for every instance in the
# fleet at once -- no `kipi update` run could ever have cleared it, because the
# thing it demanded is the one hook update refuses to ship. A gate nothing can
# pass is not strict, it is broken, and it reads as a fleet-wide instance defect.
#
# NOT A WEAKENING, AND THE NUMBERS ARE THE ARGUMENT. The two guard sets are 41 and
# 41. Switching the reference DROPS one requirement (settings-template-sync-check.py,
# which can never be satisfied) and ADDS one (instance-automation-guard.py, which
# is FLEET_ONLY: it ships to instances and the skeleton self-detects and no-ops, so
# the old reference could not require it and the new one does). The hook EVENT sets
# of the two files are identical, so nothing changes there.
SETTINGS_REL=".claude/settings.json"
# Fall back to the runtime file when no template exists, so a skeleton that has
# not adopted the template still gets a comparison rather than a silent pass.
SKEL_SETTINGS="$SKELETON/settings-template.json"
[ -f "$SKEL_SETTINGS" ] || SKEL_SETTINGS="$SKELETON/$SETTINGS_REL"
if [ ! -f "$REPO_PATH/$SETTINGS_REL" ]; then
  # NO PROJECT SETTINGS: JUDGE THE SET THE WORKER SUPPLIES (ASK-3529). This used
  # to refuse outright, and the only cure it knew was seeding the template's 66
  # hook commands into the target, which for a live non-instance repo means
  # auto-commit and the updater firing in every session there. So a repo that is
  # not an instance could never be entered. Now linear-worker.sh starts the agent
  # with `claude -p --settings <skeleton guard set>` whenever the issue tree has
  # no .claude/settings.json, and this branch proves that set resolves. The set
  # and this check come from ONE renderer, so what is approved here is what the
  # agent gets.
  #
  # Supplied ONLY when the target has none, because --settings ADDS to project
  # settings (measured 2026-10-31, see the renderer's header): supplying it to a
  # repo that has settings fires every guard twice. A repo WITH settings stays on
  # the parity branch below, unchanged.
  #
  # FAIL CLOSED, both ways: no renderer in this skeleton refuses, and a set that
  # names a guard the skeleton lacks refuses, naming it.
  #
  # KNOWN GAP, NOT THIS CHANGE'S: this judges $REPO_PATH, the main checkout,
  # while the agent runs in a tree cut from origin's default branch, and the
  # worker decides on THAT tree. If the two disagree about .claude/settings.json
  # the agent can run under settings this check never read. That is ASK-3528.
  GUARD_GEN="$SKELETON/q-system/.q-system/scripts/skeleton-guard-settings.py"
  if [ ! -f "$GUARD_GEN" ]; then
    refuse "hooks" "$REPO_PATH/$SETTINGS_REL is missing and this skeleton has no skeleton-guard-settings.py to supply the guard set"
  elif GUARD_SET="$(python3 "$GUARD_GEN" --check 2>&1)"; then
    printf 'NOTE hooks: %s has no %s; the worker supplies the skeleton guard set (%s)\n' \
      "$REPO_PATH" "$SETTINGS_REL" "${GUARD_SET#skeleton guard set resolves: }"
  else
    refuse "hooks" "$REPO_PATH/$SETTINGS_REL is missing and the skeleton-supplied guard set does not resolve: ${GUARD_SET#skeleton guard set does not resolve: }"
  fi
else
  # A FUNCTION, NOT AN INLINE $( ), so the repair below can ask the same question
  # a second time after the updater ran. One copy of the parity rule, two calls.
  parity_gap() {
  python3 - "$SKEL_SETTINGS" "$REPO_PATH/$SETTINGS_REL" "$SKELETON" "$REPO_PATH" <<'PY' 2>/dev/null
import json, sys
try:
    skel = json.load(open(sys.argv[1])).get("hooks", {})
    repo = json.load(open(sys.argv[2])).get("hooks", {})
except Exception as e:
    print("UNREADABLE:%s" % e)
    sys.exit(0)
# An event present but wired to nothing is the same hole as an absent event.
# EVENT NAMES ARE NOT PARITY (codex finding-3). A target that keeps a nonempty
# hook under every event while dropping a blocking guard still had every event
# name present, so the first version of this passed it. What is being claimed is
# that the guards the skeleton runs also run there, so compare the SCRIPTS.
import re
def scripts(h):
    out = set()
    for arr in h.values():
        for matcher in arr or []:
            for hk in matcher.get("hooks", []) or []:
                for m in re.findall(r"[\w.-]+\.(?:py|sh)", hk.get("command", "") or ""):
                    out.add(m)
    return out
# JUDGE WHAT THE AGENT RUNS: THE TREE OWN HOOKS PLUS THE WORKER OVERLAY
# (ASK-5212). Since ASK-3957 linear-worker.sh hands a tree WITH settings the
# skeleton guard hooks it lacks (`skeleton-guard-settings.py --for-tree`, through
# `claude -p --settings`). This branch kept demanding the tree carry every guard
# itself, so a non-instance repo with a small settings file of its own was
# refused every tick for weeks (chief, from 2026-11-25) on guards its agent
# was in fact given. Same renderer, same call, so what is approved here is what
# the agent gets, the rule the no-settings branch above already follows.
#
# HOOKS NO OVERLAY CAN CARRY (EXCLUDED in the renderer) stay required for a tree
# with the instance layout (q-system/.q-system/), where they work and the fleet
# updater ships them. A tree without that layout is exempt from them, exactly as
# the no-settings branch is: they write instance files or report on the skeleton,
# so they break there (the renderer header names the measured reason for each).
#
# FAIL CLOSED: if the renderer is missing or raises, nothing is supplied or
# exempt and the old strict parity decides, which refuses such a tree as before.
import importlib.util, os
supplied, exempt, overlay_note = set(), set(), ""
try:
    _gen = os.path.join(sys.argv[3], "q-system", ".q-system", "scripts", "skeleton-guard-settings.py")
    _spec = importlib.util.spec_from_file_location("skeleton_guard_settings", _gen)
    _mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    _overlay_hooks = (_mod.overlay_for_tree(sys.argv[4])[0] or {}).get("hooks") or {}
    for _event, _groups in _overlay_hooks.items():
        repo[_event] = list(repo.get(_event) or []) + list(_groups)
    supplied = scripts(_overlay_hooks)
    if not os.path.isdir(os.path.join(sys.argv[4], "q-system", ".q-system")):
        # The renderer drops a whole ROW when it names any EXCLUDED script, so a
        # script named only in dropped rows (slack-notify.sh, in the tripwire
        # self-heal row) is exempt with it; one also named in a kept row is not.
        _dropped, _kept = set(), set()
        for _arr in skel.values():
            for _g in _arr or []:
                for _h in _g.get("hooks", []) or []:
                    _names = set(re.findall(r"[\w.-]+\.(?:py|sh)", _h.get("command", "") or ""))
                    (_dropped if _names & set(_mod.EXCLUDED) else _kept).update(_names)
        exempt = _dropped - _kept
except Exception as e:
    overlay_note = "overlay=unavailable(%s)" % type(e).__name__
missing_events = sorted(set(skel) - {k for k, v in repo.items() if v})
missing_scripts = sorted(scripts(skel) - scripts(repo) - exempt)
# A NAME IS NOT AN EXECUTABLE. Comparing basenames pulled out of settings.json
# passed a repo that copied settings.json and none of the guard files -- the
# green fixture in this test suite was itself that shape. Resolve each guard the
# skeleton wires and require the file to actually be present in the target.
import os
# A GUARD IS ABSENT ONLY IF NO SKELETON PATH FOR IT EXISTS IN THE TARGET.
#
# The previous rule took hits[:1] -- the first os.walk hit anywhere under the
# skeleton -- and demanded THAT exact relative path in the instance. The skeleton
# root also holds PR review worktrees (.pr31rev/, .pr25rev/) and template-repo/,
# none of which ship to any instance, so the first hit routinely resolved to a
# path no instance could ever have.
#
# Measured 2026-08-14 against both dispatch-enabled repos by replicating this block
# verbatim: each reported 36 guards absent, 35 of them PHANTOM -- present in the
# instance at a different skeleton path, e.g. a lint script resolving to its copy
# inside a PR review worktree instead of its shipped location. Exactly ONE was
# real. os.walk order is not stable across machines either, so the same repo could
# pass or fail depending on directory iteration.
#
# NO INSTANCE NAMES ABOVE, DELIBERATELY. This file ships to every instance, so
# validate-separation Gate 1.2 sweeps it for live instance names and the first cut
# of this comment named the two repos and turned CI red. The measurement is the
# durable part; the names belong in the PR body. A text check cannot tell a rule
# from a mention of one, which is why this warning names no repo either.
#
# This is NOT a loosening. The check still demands the guard file exist in the
# target; it stops demanding it exist at a path that only ever existed inside a
# scratch worktree. After this fix both repos still REFUSE -- on the one real
# absence -- which is the proof it did not go soft.
SKIP_DIRS = {'.git', 'node_modules', '__pycache__', '.venv', '.pytest_cache',
             'template-repo', 'worktrees'}


def _shipping(dirname):
    """Directories that never reach an instance, so never define the guard path."""
    if dirname in SKIP_DIRS:
        return False
    # Review/scratch worktrees this repo creates at its own root. `.q-system` is a
    # real shipped directory, so dotted names are filtered by prefix, not wholesale.
    for junk in ('.pr', '.wt-', '.fable-wt', '.sana-tmp'):
        if dirname.startswith(junk):
            return False
    return True


skel_root, repo_root = sys.argv[3], sys.argv[4]
absent = []
for rel in sorted(scripts(skel) - supplied - exempt):
    # A supplied guard runs from an absolute path in the pinned skeleton, never from
    # the tree, so its file need not be in the tree (ASK-5212).
    hits = []
    for base, dirs, files in os.walk(skel_root):
        dirs[:] = [d for d in dirs if _shipping(d)]
        if rel in files:
            hits.append(os.path.relpath(os.path.join(base, rel), skel_root))
    # Sorted so the reported path is deterministic rather than walk-order dependent.
    hits.sort()
    if hits and not any(os.path.isfile(os.path.join(repo_root, h)) for h in hits):
        absent.append(hits[0])
parts = []
if missing_events:
    parts.append("events=" + "/".join(missing_events))
if missing_scripts:
    parts.append("guards=" + "/".join(missing_scripts[:6]) + ("..." if len(missing_scripts) > 6 else ""))
if absent:
    parts.append("absent=" + "/".join(os.path.basename(a) for a in absent[:6]) + ("..." if len(absent) > 6 else ""))
print(";".join(parts))
PY
  }

  # NO REPAIR HERE: THE REFUSAL NAMES THE JOB THAT CLEARS IT (ASK-7759 wave 3).
  # PR #1367 ran kipi-update.sh --only <name> from here on a parity gap. Live it
  # could never repair: dispatch runs this script from its pinned checkout, a
  # detached-HEAD worktree with an origin remote, and the updater aborts there
  # ("ABORT: the skeleton is not on main. HEAD is detached."). Every attempt cost
  # 66 to 71 s inside the dispatcher's serial pick loop and wrote
  # kipi-update.skeleton.run into the shared .git, so a real update started in
  # that window refused. Fixing the branch check would have been worse: the
  # updater commits system-owned dirty files and "untrack never-commit" files in
  # the instance's MAIN checkout before its dirty-tree guard, which
  # RULE-2026-10-30-A forbids the worker to do. Refusals for this check: 0 in the
  # 7 days before 2026-12-21, so a self-repair bought nothing.
  #
  # The one unattended writer of instance hooks is lessons-daily.sh
  # (com.kipi.lessons-daily), whose fan-out runs kipi-update.sh from the shared
  # main checkout on main. The FAIL line names it, its next run read from the
  # tracked plist template, and the kickstart that runs it now. Preflight does
  # not kickstart it: the job distills lessons, fans out to every instance for
  # about an hour and posts a summary, which is not a per-refusal cost.
  # A repo with no registry row is not in that fan-out, and the line says so.
  clear_note() {
    python3 - "$SKELETON/instance-registry.json" "$REPO_PATH" \
      "$SKELETON/q-system/.q-system/scripts/com.kipi.lessons-daily.plist" <<'PY' 2>/dev/null \
      || echo "nothing picks this up: the clearing job could not be named (preflight's own reader failed)"
import datetime, json, os, plistlib, sys
reg, repo, plist = sys.argv[1:4]
try:
    rows = json.load(open(reg)).get("instances") or []
except Exception:
    rows = []
want = os.path.realpath(repo)
name = next((r["name"] for r in rows if isinstance(r, dict) and r.get("name") and r.get("path")
             and os.path.realpath(os.path.expanduser(r["path"])) == want), None)
if not name:
    print("nothing picks this up: no row in instance-registry.json names this path, so the "
          "lessons-daily fan-out never syncs its hooks; a registry row or a hand sync in this repo clears it")
    sys.exit(0)
try:
    cal = plistlib.load(open(plist, "rb"))["StartCalendarInterval"]
    hh, mm = int(cal["Hour"]), int(cal.get("Minute", 0))
except Exception as e:
    print("cleared by lessons-daily.sh (com.kipi.lessons-daily) fanning kipi-update.sh out to %s; "
          "its run time could not be read from %s (%s)" % (name, plist, type(e).__name__))
    sys.exit(0)
# A test pins the clock; the clock only changes the printed time, never the verdict.
clock = os.environ.get("KIPI_PREFLIGHT_CLOCK")
now = datetime.datetime.fromisoformat(clock) if clock else datetime.datetime.now()
nxt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
if nxt <= now:
    nxt += datetime.timedelta(days=1)
print("cleared by lessons-daily.sh (com.kipi.lessons-daily) fanning kipi-update.sh out to %s, "
      "next run %s local; to run it now, kickstart gui/%d/com.kipi.lessons-daily"
      % (name, nxt.strftime("%Y-%m-%d %H:%M"), os.getuid()))
PY
  }

  MISSING="$(parity_gap)"
  case "$MISSING" in
    UNREADABLE:*) refuse "hooks" "settings.json could not be parsed (${MISSING#UNREADABLE:})" ;;
    "")           : ;;
    *)            refuse "hooks" "hook parity with the skeleton is incomplete: $MISSING ($(clear_note))" ;;
  esac
fi

# --- 4. remote ------------------------------------------------------------
# The registry row must PIN the remote, and origin must match it exactly.
#
# ABSENCE IS NOT CONSENT: a row with no pinned remote refuses rather than trusting
# whatever origin happens to say. Otherwise a mistyped path, a repo moved on disk,
# or a re-pointed origin silently redirects an agent's push to somebody else's
# GitHub repo, and every log line still reads normally.
if [ -z "$EXPECTED_REMOTE" ]; then
  refuse "remote" "the registry row pins no expected_remote; an unpinned repo is never entered"
else
  ACTUAL_REMOTE="$(git -C "$REPO_PATH" remote get-url origin 2>/dev/null)"
  if [ -z "$ACTUAL_REMOTE" ]; then
    refuse "remote" "no origin remote is configured in $REPO_PATH"
  elif [ "$ACTUAL_REMOTE" != "$EXPECTED_REMOTE" ]; then
    refuse "remote" "origin is $ACTUAL_REMOTE but the registry pins $EXPECTED_REMOTE"
  fi
fi

# --- 5. dirty: RETIRED as a refusal (ASK-3526); only "is it a git repo" stays --
# This refused any repo whose main checkout had uncommitted changes, on the
# premise "an agent that branches, commits and opens a PR from that tree sweeps
# their work-in-progress into its own diff". Same false premise as check 2,
# measured 2026-10-30: the worker never uses that tree. linear-worker.sh cuts
# every issue tree with `git -C "$TARGET_REPO" worktree add -B <branch> <tree>
# origin/...` and otherwise only fetches and reads refs there; nothing runs
# checkout, merge, reset, stash or commit in the main checkout. A human's
# uncommitted work cannot reach an agent's diff with this refusal or without it.
#
# What it did do: the founder's live repos always carry uncommitted output (the
# consulting root had 623 changes, one engagement repo 2338), so every client
# repo was refused on every tick and RULE-2026-10-30-A ("The unattended agent
# should and can reach client repos to work on the tickets") could never take
# effect. The human-work protection is now a structural assertion in
# test-repo-preflight.sh case 2h: it fails if linear-worker.sh or converge.sh aim
# any git verb other than fetch, worktree or rev-parse at $TARGET_REPO, or cd into
# it, and converge's receipt_tree() skips the main checkout. pr-review-agent.sh
# also deletes refs in the same repository (update-ref -d), which touches refs,
# never a working tree.
#
# Never commit, stash or discard in a main checkout to make a repo enterable.
if ! git -C "$REPO_PATH" rev-parse --git-dir >/dev/null 2>&1; then
  refuse "git" "$REPO_PATH is not a git repository"
fi

# --- slug, for the two GitHub-side checks ---------------------------------
# Derived from the PINNED remote, never from the repo's own origin. If a repo's
# origin has been re-pointed, check 4 has already refused -- but deriving the API
# target from the pin as well means a spoofed local origin can never aim these
# queries at a repo the registry did not name.
slug_of() {
  case "$1" in
    git@*:*)          printf '%s' "${1#*:}" ;;
    https://*|http://*) printf '%s' "${1#*://*/}" ;;
    *)                printf '%s' "" ;;
  esac
}
SLUG="$(slug_of "$EXPECTED_REMOTE")"; SLUG="${SLUG%.git}"

# --- 6. credentials -------------------------------------------------------
# gh is what pushes the branch and arms auto-merge. Discovering the token is dead
# AFTER an agent has run for twenty minutes wastes the work; discovering it can
# see a repo it should not is worse.
if ! command -v gh >/dev/null 2>&1; then
  refuse "credentials" "gh is not on PATH, so no push or auto-merge could succeed"
elif ! gh auth status >/dev/null 2>&1; then
  refuse "credentials" "gh auth status failed; the token is missing or expired"
elif [ -z "$SLUG" ]; then
  refuse "credentials" "could not derive an owner/repo slug from '$EXPECTED_REMOTE'"
fi

# GITHUB REFUSING TO ANSWER IS NOT A FACT ABOUT THE REPO (ASK-7444). On 2026-12-23 from 6:46 to
# 6:47 PM PT the login's hourly GraphQL points were used up, `gh repo view` exited 1, and this
# file said "the current gh token cannot see" three repos whose 35 to 53 tickets then waited. So
# the repo is asked for once, over REST, which has its own hourly limit; and a read GitHub refuses
# (gh_read.py exits 75) is its own check, could-not-read, which clears by itself at the reset.
GH_READ="$(dirname "${BASH_SOURCE[0]}")/gh_read.py"
gh_read() { if [ -f "$GH_READ" ]; then python3 "$GH_READ" "$@"; else gh "$@"; fi; }
READ_ERR="$(mktemp "${TMPDIR:-/tmp}/preflight-gh.XXXXXX")"
trap 'rm -f -- "$READ_ERR"' EXIT
DEFAULT_BRANCH=""; REPO_RC=0
if [ -n "$SLUG" ] && command -v gh >/dev/null 2>&1; then
  DEFAULT_BRANCH="$(gh_read api "repos/$SLUG" --jq .default_branch 2>"$READ_ERR")"; REPO_RC=$?
  DEFAULT_BRANCH="$(printf '%s' "$DEFAULT_BRANCH" | tr -d '[:space:]')"
  if [ "$REPO_RC" = 75 ]; then
    refuse "could-not-read" "$SLUG: $(cat "$READ_ERR")"
  elif [ "$REPO_RC" != 0 ]; then
    refuse "credentials" "the current gh token cannot see $SLUG"
  fi
fi

# --- 7. branch-protection -------------------------------------------------
# THE ONE THAT MATTERS MOST FOR A CLIENT REPO. This loop arms auto-merge on its
# own PRs. On an unprotected default branch that means agent-authored code lands
# in a client's main with no review and no required check -- the whole review
# apparatus becomes decorative the moment protection is off.
#
# Unanswerable REFUSES (fail closed). A 404 from the protection endpoint is what
# GitHub returns for "no protection configured", and it is indistinguishable here
# from a permissions problem. Both mean the same thing for our purposes: we cannot
# show that main is protected, so we do not enter.
if [ -z "$SLUG" ]; then
  refuse "branch-protection" "no slug to query (see the remote check)"
elif ! command -v gh >/dev/null 2>&1; then
  refuse "branch-protection" "gh is not on PATH, so protection cannot be confirmed"
elif [ "$REPO_RC" != 75 ]; then
  if [ "$REPO_RC" != 0 ] || [ -z "$DEFAULT_BRANCH" ]; then
    refuse "branch-protection" "could not read the default branch for $SLUG"
  else
    PROT_JSON="$(gh_read api "repos/$SLUG/branches/$DEFAULT_BRANCH/protection" 2>"$READ_ERR")"; PROT_RC=$?
    if [ "$PROT_RC" = 75 ]; then
      refuse "could-not-read" "the branch protection of $SLUG: $(cat "$READ_ERR")"
    elif [ -z "$PROT_JSON" ]; then
      refuse "branch-protection" "$SLUG@$DEFAULT_BRANCH reports no branch protection; auto-merge would land unreviewed code"
    else
      # PRESENCE OF PROTECTION IS NOT A REVIEW GATE. The first cut accepted any
      # successful response, so a branch protected only against force-pushes
      # passed -- while the worker arms auto-merge and lands code immediately.
      # "Protected" is not the property being relied on; "a human or a check has
      # to pass before this merges" is. Parse for that specifically.
      # QUOTED HEREDOC + ENV, NOT python3 -c "...". The inline -c form sat inside
      # $( ) and broke bash parsing at RUNTIME ONLY -- syntax checks passed and the
      # failure showed up as "bad substitution" the first time a fixture reached
      # this branch. The heredoc is quoted so nothing expands, and the payload
      # travels in the environment instead of through another layer of quotes.
      #
      # ANY CHECK IS NOT THE REVIEWER'S CHECK (ASK-7570). chief PR 703 merged one second after
      # auto-merge was armed, with no verdict, because main required two other checks. A repo
      # named here must require each of these; every other repo keeps the rule above.
      MUST_REQUIRE=""
      case "$SLUG" in
        assafkip/chief) MUST_REQUIRE="validate p1-gate kipi/reviewer-approved" ;;
      esac
      PROT_GATES="$(PROT_JSON="$PROT_JSON" MUST_REQUIRE="$MUST_REQUIRE" python3 - <<'PY' 2>/dev/null
import json, os
raw = os.environ.get("PROT_JSON") or ""
try:
    d = json.loads(raw)
except Exception:
    print("UNPARSEABLE"); raise SystemExit(0)
g = []
# Not a presence test and not truthiness. GitHub returns this key with NULL when
# review requirements are disabled, so a presence test reads "reviews are off" as
# a review gate. Truthiness was the earlier cut and it wrongly rejected a real
# gate whose object was empty. Only an explicit is-not-None test gets both right.
if d.get("required_pull_request_reviews") is not None:
    g.append("reviews")
rsc = d.get("required_status_checks") or {}
if rsc.get("contexts") or rsc.get("checks"):
    g.append("checks")
# AN ERROR BODY IS NOT A PROTECTION OBJECT (ASK-755).
#
# NO APOSTROPHE AND NO BACKTICK BELOW THIS LINE. This heredoc sits inside $( ),
# and bash tracks quotes while scanning for the closing paren even though the
# heredoc is quoted -- one apostrophe in a PYTHON COMMENT here took the whole
# script to "unexpected EOF while looking for matching quote" at line 429, with
# the error pointing 200 lines away from the character that caused it. The file
# already carries this scar once, a few lines up, for the inline -c form.
#
# The gh CLI prints the GitHub JSON error to STDOUT and its own message to
# stderr, and the caller discards stderr -- so a refused request arrived here as
# a perfectly parseable dict with
# no protection keys in it, and came out the far end as "protected but requires
# NO review and NO status check". That sentence is FALSE and it is the expensive
# kind of false: it names a fixable GitHub setting, so it sent a founder-directed
# run hunting a toggle. Measured on both opted-in repos, which are PRIVATE on a
# personal plan: GET .../protection AND GET .../rulesets both return
#   403 {"message": "Upgrade to GitHub Pro or make this repository public..."}
# There is no setting to change. The refusal was right; only its reason was
# invented. Detected by SHAPE, not by a status allowlist -- any body carrying a
# message and none of the protection keys is an error, whatever its code.
if not g and "message" in d and not any(
    k in d for k in ("required_pull_request_reviews", "required_status_checks",
                     "enforce_admins", "url")
):
    print("APIERROR:%s" % str(d.get("message", "")).replace("\n", " ")[:200])
    raise SystemExit(0)
have = set(rsc.get("contexts") or []) | {c.get("context") for c in rsc.get("checks") or []}
lacks = [c for c in os.environ.get("MUST_REQUIRE", "").split() if c not in have]
print("LACKS:" + ", ".join(lacks) if g and lacks else ",".join(g))
PY
)"
      case "$PROT_GATES" in
        UNPARSEABLE)
          refuse "branch-protection" "the protection response for $SLUG@$DEFAULT_BRANCH could not be parsed" ;;
        APIERROR:*)
          # Still a refusal -- fail closed is the whole posture of this file, and
          # "I could not read the protection" is never permission to enter. What
          # changes is that the reason is now GitHub's own words, so the reader
          # can tell an unset toggle from a plan that has no toggle to set.
          refuse "branch-protection" "GitHub refused the protection query for $SLUG@$DEFAULT_BRANCH: ${PROT_GATES#APIERROR:}" ;;
        LACKS:*)
          refuse "branch-protection" "$SLUG@$DEFAULT_BRANCH does not require ${PROT_GATES#LACKS:}; auto-merge would land code before that check answers" ;;
        "")
          refuse "branch-protection" "$SLUG@$DEFAULT_BRANCH is protected but requires NO review and NO status check; auto-merge would still land code with nothing in its way" ;;
      esac
    fi
  fi
fi

if [ "$FAILED" -ne 0 ]; then
  printf 'REFUSED %s\n' "$REPO_PATH"
  exit 1
fi
printf 'OK %s\n' "$REPO_PATH"
exit 0
