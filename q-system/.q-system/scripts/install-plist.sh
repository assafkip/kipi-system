#!/bin/bash
# portability-lint-skip-file: this script is macOS-only BY DESIGN (launchd/plutil).
# Materialize a committed plist TEMPLATE and load it into launchd.
#
# Why this exists (ASK-191): three committed plists in this directory used two
# different conventions. com.kipi.openloops-heartbeat.plist carried __KIPI_REPO__
# and __HOME__ placeholders -- but NOTHING in the repo ever substituted them, so
# the convention was text in a file, not wiring: copying that plist into
# ~/Library/LaunchAgents produced a job that tried to exec `__KIPI_REPO__/...`.
# The other two (fleet-health, linear-dor) sidestepped the missing substituter by
# hardcoding the founder's home directory, which made the skeleton unusable on
# any other machine and failed validate-separation's Full skeleton sweep.
#
# One substituter, one convention, all three templates. A template is never
# loadable as-is; it is rendered here.
#
# Usage: bash q-system/.q-system/scripts/install-plist.sh <label> [--render-only <out>]
#   e.g. bash q-system/.q-system/scripts/install-plist.sh com.kipi.fleet-health
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# scripts/ -> .q-system/ -> q-system/ -> repo root
KIPI_REPO="$(cd "$SCRIPT_DIR/../../.." && pwd)"

# THE ENUMERATOR. One function, and every caller below goes through it: --all, the
# usage listing, and the single-label lookup. Measured 2026-09-07: this used to be
# `"$SCRIPT_DIR"/com.kipi.*.plist` written out three times, so the promise in
# `kipi:22` ("install every committed launchd job") was scoped to ONE directory.
# 15 plists were committed, 12 installed, 2 announced as skipped, and
# automation/com.kipi.voice-refresh.plist was never mentioned at all -- the run
# exited 0. A partial install that reports success is worse than a failed one:
# detect_dark_jobs in fleet-health-daily.py enumerates ~/Library/LaunchAgents, so a
# job never installed even once is invisible to the watchdog as well.
#
# The set comes from the REPO (git ls-files), not from a directory listing, because
# "committed" is what the verb promises and only git knows it. The glob survives as
# the fallback for a tree that is not a git checkout (an extracted template), and
# the two are never silently interchangeable: templates_source() says which ran.
templates_source() {
  if git -C "$KIPI_REPO" rev-parse --git-dir >/dev/null 2>&1; then
    echo "git ls-files"
  else
    echo "directory glob (not a git checkout)"
  fi
}

# Emits absolute paths, one per line, sorted. A tracked-but-deleted file is dropped
# here rather than becoming a confusing "no template" error three functions later.
committed_templates() {
  if [ "$(templates_source)" = "git ls-files" ]; then
    git -C "$KIPI_REPO" ls-files -- '*/com.kipi.*.plist' 'com.kipi.*.plist' \
      | while IFS= read -r rel; do
          [ -f "$KIPI_REPO/$rel" ] && echo "$KIPI_REPO/$rel"
        done | sort
  else
    for p in "$SCRIPT_DIR"/com.kipi.*.plist; do
      [ -e "$p" ] && echo "$p"
    done | sort
  fi
}

# Resolve a label to its template path, from the same set --all walks. Before this,
# `install-plist.sh com.kipi.voice-refresh` answered "no plist template for label"
# about a template that was committed two directories away.
#
# No `| head -1` here, and that is the whole reason this is a loop with a `return`
# instead of a one-liner. `committed_templates | ... | head -1` closes the pipe as
# soon as it has its line, the upstream loop dies of SIGPIPE with status 141, and
# `set -o pipefail` hands that to the assignment, where `set -e` kills the script
# with no message. It looked like every template was broken: 12 of 13 labels failed
# and only com.kipi.weekly-improve, the alphabetically LAST one, survived, because
# it is the only label where head never closes the pipe early.
template_for_label() {
  local want="$1" p
  while IFS= read -r p; do
    if [ "$(basename "$p" .plist)" = "$want" ]; then
      echo "$p"
      return 0
    fi
  done <<EOF
$(committed_templates)
EOF
  return 0
}

usage() {
  echo "usage: install-plist.sh <label> [--render-only <output-path>] | --pinned | --all | --missing" >&2
  echo "labels available (from $(templates_source)):" >&2
  committed_templates | while IFS= read -r p; do
    echo "  $(basename "$p" .plist)" >&2
  done
}

if [ $# -lt 1 ]; then
  usage
  exit 2
fi

# --all: install EVERY committed template. Added 2026-08-14 (ASK-729, Codex review
# of #147/#143 major). Six templates were committed and NOTHING called the
# installer, so a merge taught no machine to run any of them -- every job ran only
# where somebody had typed the command by hand. A scheduled job that exists on one
# laptop is not a mechanism. This is the caller, so a fresh checkout can arm the
# fleet's jobs in one step, and each install still reports its own result rather
# than the loop reporting a single aggregate success.
#
# --missing: the same walk, but it installs ONLY a template with no job in
# ~/Library/LaunchAgents yet (ASK-1130). It is the mode the fleet updater calls
# after every sync, so a merged com.kipi.*.plist gets armed without anyone typing
# a command. An already-installed job is never touched, and that is the safety
# argument, not a convenience:
#   * its plist is not rewritten, so it keeps pointing where it points and a live
#     value set during an incident survives (fleet-health's REPORT, NEVER REPAIR);
#   * it is never booted out, so a job that is running right now (lessons-daily
#     is the job that runs the updater) is not killed by its own update.
# A label in the paused ledger is skipped too: paused is a decision somebody made,
# and re-arming it on the next sync would overrule them silently.
MODE="$1"
# THE MIGRATION STEP (ASK-3966, PR #632 review, major 1). A label moved to its own
# pinned checkout renders differently from the job already installed, and
# fleet-health's plist-drift detector files one Linear issue per drifted label until
# it is reinstalled. --pinned reinstalls exactly the labels job-checkouts.json pins.
#
# IT WALKS WITH --all AND --missing, NOT BESIDE THEM (ASK-3969, PR #632 round 2). Its
# first cut was its own loop, so it skipped every guard the walk carries: a retired,
# skeleton-only or disabled label was re-armed, and in a repo the table does not
# apply to it pinned nothing and reported success. Inside the walk it inherits each
# guard from the one copy. Its own rule: the table must pin something HERE.
# A job that is installed, not loaded and NOT paused is reinstalled and loaded like
# any other. By fleet-health's contract that state is a dark job, not a decision: a
# stop someone meant is recorded in launchd intent or the pause ledger, which the
# disabled guard above honours (PR #641 round 1: treating it as a stop made one
# transient bootstrap failure permanent, reported as reinstalled).
if [ "$MODE" = "--all" ] || [ "$MODE" = "--missing" ] || [ "$MODE" = "--pinned" ]; then
  # REFUSE FROM A WORKTREE. Measured the hard way 2026-08-14: running --all from a
  # git worktree rewrote every live job to point at that worktree, including the
  # dispatcher, seconds before the directory was to be deleted. One label is a
  # deliberate act on one job; --all is a fleet-wide rewrite, and aiming that at a
  # temporary checkout silently disarms every scheduled job on the machine.
  if [ -f "$KIPI_REPO/.git" ] || [ ! -d "$KIPI_REPO/.git" ]; then
    echo "REFUSED: $MODE only runs from the primary checkout, not a worktree." >&2
    echo "  resolved KIPI_REPO=$KIPI_REPO" >&2
    echo "  every installed job would point here and break when it is removed." >&2
    echo "  install a single label instead: install-plist.sh <label>" >&2
    exit 2
  fi
  # SKELETON-ONLY templates are skipped outside the skeleton. A template that
  # carries the marker `kipi-scope: skeleton-only` (com.kipi.lessons-daily: its
  # job shells kipi-update.sh, which only works in the skeleton) must never be
  # armed by --all from an instance checkout; that would rebind the label to the
  # instance and recreate the collision the marker exists to prevent (Codex
  # adversarial review, issue lr-lessons-label-collision). Skeleton-ness is the
  # registry's word, not the directory's: instance-registry.json at this root
  # naming this root as the skeleton.
  _skeleton=""
  if [ -f "$KIPI_REPO/instance-registry.json" ]; then
    _skeleton="$(python3 -c 'import json,sys,os; print(os.path.realpath(json.load(open(sys.argv[1]))["skeleton"]["path"]))' "$KIPI_REPO/instance-registry.json" 2>/dev/null || true)"
  fi
  # --missing RUNS ONLY FROM THE REGISTRY SKELETON, and the check lives here rather
  # than only in kipi-update.sh's arm_new_jobs so that a SECOND caller cannot lose
  # it by not knowing it existed. lessons-daily.sh is that second caller: it arms
  # jobs on a nothing-published day, when it never reaches the updater at all. A
  # guard that only one call site implements is a guard with an expiry date.
  if [ "$MODE" = "--missing" ] && [ "$(cd "$KIPI_REPO" && pwd -P)" != "$_skeleton" ]; then
    echo "REFUSED: --missing only runs from the registry skeleton." >&2
    echo "  resolved KIPI_REPO=$KIPI_REPO" >&2
    echo "  registry skeleton=${_skeleton:-<none declared>}" >&2
    echo "  install a single label instead: install-plist.sh <label>" >&2
    exit 2
  fi
  # WHAT COUNTS AS DISABLED. One reader, launchd-intent-verify's `load_intent`,
  # which is already the only thing that merges ~/.config/kipi/launchd-intent.json
  # with BOTH pause ledgers and resolves the disagreements. This used to read
  # launchd-health-check's `load_paused_labels` instead, which sees the two ledger
  # files and not the manifest, so a label declared `intent: disabled` and absent
  # from a ledger was armed.
  # Fail CLOSED: if the set cannot be resolved, --missing arms nothing, because
  # arming a job somebody stopped is the harm this mode must not do.
  # --pinned: the labels the table pins, and only if it applies to THIS repo
  # (applies_to_ident, the origin basename, read as the single-label path reads it).
  # A table that pins nothing here is a refusal, never a quiet success.
  _pinned=""
  if [ "$MODE" = "--pinned" ]; then
    _ident="$(git -C "$KIPI_REPO" remote get-url origin 2>/dev/null || true)"
    _ident="${_ident##*/}"; _ident="${_ident%.git}"
    if ! _pinned="$(python3 - "$KIPI_REPO/q-system/.q-system/job-checkouts.json" "$_ident" <<'PY'
import json, sys
t = json.load(open(sys.argv[1]))
if sys.argv[2] != t.get("applies_to_ident"):
    sys.exit("job-checkouts.json applies to %r and this repo is %r" % (t.get("applies_to_ident"), sys.argv[2]))
print("\n".join(t.get("pinned") or []))
PY
    )" || [ -z "$_pinned" ]; then
      echo "REFUSED: --pinned pins nothing in this repo (job-checkouts.json unreadable, empty, or for another repo); nothing installed." >&2
      exit 2
    fi
  fi
  _disabled=""
  if [ "$MODE" = "--missing" ] || [ "$MODE" = "--pinned" ]; then
    if ! _disabled="$(python3 - "$SCRIPT_DIR/launchd-intent-verify.py" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("iv", sys.argv[1])
iv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(iv)
texts = [t for t in (iv.read_text(p) for p in iv.LEGACY_PAUSED_FILES) if t]
intent, _conflicts = iv.load_intent(iv.read_text(iv.INTENT_MANIFEST), texts)
print("\n".join(sorted(k for k, v in intent.items() if v == iv.DISABLED)))
PY
    )"; then
      echo "REFUSED: $MODE could not resolve the disabled-label set; arming nothing." >&2
      exit 2
    fi
  fi
  rc=0
  _n_installed=0
  _n_present=0
  _n_skipped=0
  _n_failed=0
  _failed_labels=""
  echo "install-jobs: enumerating committed templates via $(templates_source)"
  while IFS= read -r _p; do
    [ -e "$_p" ] || continue
    _label="$(basename "$_p" .plist)"
    if [ "$MODE" = "--pinned" ] && ! grep -qxF "$_label" <<<"$_pinned"; then
      continue
    fi
    # RETIREMENT DECLARED IN THE TREE, and this is the signal that travels.
    # The sidecar check further down (`<label>.plist.retired-<date>` in
    # ~/Library/LaunchAgents) reads UNTRACKED machine-local state: it is real on
    # the founder's laptop and absent on a second machine, a restored HOME, a
    # fresh clone and every instance checkout. On any of those the four
    # RULE-2026-09-11-A posters read as brand-new jobs again and an unattended
    # sync re-arms and bootstraps the #general posting he asked to stop. So the
    # committed template carries its own retirement, read the same way the
    # `kipi-scope:` marker above it is, and both modes honour it: re-arming a
    # retired job in bulk is the harm, and `--all` is as bulk as `--missing`.
    # Bringing one back is a deliberate single-label act -- `install-plist.sh
    # <label>` is unaffected, which is exactly the documented rollback.
    if grep -q "kipi-retired:" "$_p"; then
      echo "  skipped (retired, declared): $_label"
      _n_skipped=$((_n_skipped + 1))
      continue
    fi
    if grep -q "kipi-scope: skeleton-only" "$_p" && [ "$(cd "$KIPI_REPO" && pwd -P)" != "$_skeleton" ]; then
      echo "  skipped (skeleton-only): $_label"
      _n_skipped=$((_n_skipped + 1))
      continue
    fi
    if [ "$MODE" = "--missing" ] || [ "$MODE" = "--pinned" ]; then
      # Kept as its own nested if: test-updater-arms-new-jobs.py mutates this exact
      # line (PR #641 round 1), so it must read the same as it always has.
      if [ "$MODE" = "--missing" ]; then
        if [ -e "$HOME/Library/LaunchAgents/$_label.plist" ]; then
          _n_present=$((_n_present + 1))
          continue
        fi
      fi
      # A MISSING PLIST IS NOT THE SAME AS A NEW JOB, and reading it that way is
      # how this mode resurrects work the founder deliberately stopped. The fleet
      # retires a job by renaming its plist to `<label>.plist.retired-<date>` and
      # leaving the template committed -- the rollback note for RULE-2026-09-11-A
      # is literally "rename plist back + bootstrap". Measured on the founder's
      # machine 2026-09-23 before this skip existed: of the 7 committed templates
      # with no installed plist, 4 were retired by founder directive on 2026-09-11
      # (morning-brief, morning-brief-deadman, morning-inbox, linear-daily-digest)
      # and 2 more carry .retired-2026-08-01 sidecars. An unattended sync would
      # have re-armed and bootstrapped every one of them, and the founder's only
      # signal would have been the #general posts he had asked to stop.
      if compgen -G "$HOME/Library/LaunchAgents/$_label.plist.retired*" >/dev/null; then
        echo "  skipped (retired): $_label"
        _n_skipped=$((_n_skipped + 1))
        continue
      fi
      if grep -qxF "$_label" <<<"$_disabled"; then
        echo "  skipped (disabled): $_label"
        _n_skipped=$((_n_skipped + 1))
        continue
      fi
    fi
    if bash "$0" "$_label"; then
      _n_installed=$((_n_installed + 1))
    else
      rc=1
      _n_failed=$((_n_failed + 1))
      _failed_labels="$_failed_labels $_label"
      echo "  FAILED: $_label" >&2
      # ROLL BACK THE HALF-INSTALL so the next run retries and reports again.
      # install-plist stages and validates before it moves, but the bootstrap is
      # the LAST step and it can fail on its own (a bad interval, an I/O error)
      # with the plist already in LaunchAgents. --missing would then count that
      # label as already-installed-untouched from the second run on: the job never
      # runs, the alarm fires exactly once, and the fleet looks healthy.
      # Safe by the mode's own precondition -- every label reaching here had NO
      # plist before this attempt, so this can never delete a working job's plist.
      # An `&&` one-liner here would be a failing simple command under `set -e`
      # on every --all run, so this stays a real if.
      if [ "$MODE" = "--missing" ]; then rm -f "$HOME/Library/LaunchAgents/$_label.plist"; fi
    fi
  done <<EOF
$(committed_templates)
EOF

  # THE COUNT IS THE POINT. Before 2026-09-07 this loop ended at `exit "$rc"` and
  # printed no total, so a run that installed 12 of 15 committed jobs looked exactly
  # like a run that installed all of them: a wall of per-job success lines and exit
  # 0. The founder's only signal was silence. Every committed label now lands in
  # exactly one of these three counts, and a template that could not be installed
  # is named and carries the exit code out.
  if [ "$MODE" = "--pinned" ]; then
    echo "install-jobs: $_n_installed pinned job(s) reinstalled, $_n_skipped skipped, $_n_failed failed (of $(printf '%s\n' "$_pinned" | grep -c .) pinned)"
  elif [ "$MODE" = "--missing" ]; then
    echo "install-jobs: $_n_installed newly installed, $_n_present already installed (untouched), $_n_skipped skipped, $_n_failed failed (of $((_n_installed + _n_present + _n_skipped + _n_failed)) committed)"
  else
    echo "install-jobs: $_n_installed installed, $_n_skipped skipped, $_n_failed failed (of $((_n_installed + _n_skipped + _n_failed)) committed)"
  fi
  if [ "$_n_failed" -gt 0 ]; then
    echo "install-jobs: could not install:$_failed_labels" >&2
  fi
  exit "$rc"
fi

LABEL="$1"
shift
TEMPLATE="$(template_for_label "$LABEL")"

if [ -z "$TEMPLATE" ] || [ ! -f "$TEMPLATE" ]; then
  echo "ERROR: no committed plist template for label '$LABEL' (searched via $(templates_source))" >&2
  usage
  exit 2
fi

RENDER_ONLY=""
if [ "${1:-}" = "--render-only" ]; then
  if [ -z "${2:-}" ]; then
    echo "ERROR: --render-only needs an output path" >&2
    exit 2
  fi
  RENDER_ONLY="$2"
fi

# ASK-1178: __USER__ joined __KIPI_REPO__ and __HOME__ because a launchd job that
# shells the `claude` CLI needs USER/LOGNAME set. Measured 2026-08-30: with them
# absent the CLI answers "Not logged in - please run /login" (the keychain lookup
# needs them); with USER set, the same command returned a real calendar answer.
# Adding the token WITHOUT adding it to assert_rendered below would have been the
# worse half of the change: an unsubstituted placeholder that plutil accepts and
# launchd fails on at fire time, silently, which is the exact class assert_rendered
# was written for.
# ONE LINE, and it has to stay one line. test-install-plist.sh builds its negative
# self-test by neutering the substituter with `sed -i 's|^  sed -e .*$|  cat ...|'`.
# The first version of the __USER__ change wrapped this onto a second line; the
# harness replaced line one and left `      -e "s|__USER__|..."` dangling, so the
# CONTROL case exited 127 and the whole probe proved nothing. The test was right
# and the code was wrong: a renderer whose shape the harness depends on is part of
# the harness contract.
# __ROOT__ joined the set 2026-09-07 with the enumerator widening. It is
# automation/com.kipi.voice-refresh.plist's spelling of the repo root: that template
# was written against its own installer (automation/install-voice-refresh.sh) while
# it sat outside the glob, so it never had to agree with anything. Now that --all
# reaches it, one substituter handles both spellings rather than the file being
# reachable and unrenderable, which is a louder failure than the silence it replaces
# but still a failure.
RENDER_USER="$(id -un)"

# WHERE THE JOB RUNS (ASK-3966). Founder, 2026-11-08: "ensure everyitng runs on
# separate work trees so things done conflict". Every job used to run its code from
# THIS checkout, the shared one a human works in and the orchestrator fast-forwards,
# so a fast-forward could land mid-run. Now __KIPI_REPO__ renders as the job's own
# worktree, <HOME>/<pinned_root>/<label>/<ident>, and kipi-job-pinned.sh is put in
# front of its ProgramArguments to advance that tree at the start of each run. The
# labels that still need the shared checkout are listed, with a reason, a ticket and
# an expiry, in job-checkouts.json; that table is the only place this is decided.
#
# Only for the repo the table names (applies_to_ident, the origin basename). This
# script ships to every instance, and an instance on another default branch, or one
# whose jobs write their own state, must not change behaviour because the skeleton
# did. No table, or another repo: the old rendering, unchanged.
JOB_TABLE="$KIPI_REPO/q-system/.q-system/job-checkouts.json"
JOB_REPO=""
if [ -f "$JOB_TABLE" ]; then
  _ident="$(git -C "$KIPI_REPO" remote get-url origin 2>/dev/null || true)"
  _ident="${_ident##*/}"; _ident="${_ident%.git}"
  JOB_REPO="$(python3 - "$JOB_TABLE" "$LABEL" "$HOME" "$_ident" <<'PY'
import json, os, sys
table, label, home, ident = sys.argv[1:5]
try:
    t = json.load(open(table))
except (OSError, ValueError) as e:
    sys.exit("job-checkouts.json is unreadable: %s" % e)
pinned, shared = set(t.get("pinned") or []), set(t.get("shared_exceptions") or {})
if label in pinned and label in shared:
    sys.exit("%s is both pinned and a shared exception in job-checkouts.json" % label)
# Opt-in (PR #632 review, major 1): only a listed label changes its render.
if ident != t.get("applies_to_ident") or label not in pinned:
    sys.exit(0)
print(os.path.join(home, t["pinned_root"], label, ident))
PY
)" || { echo "ERROR: could not decide where $LABEL runs (job-checkouts.json)" >&2; exit 1; }
fi
RENDER_REPO="${JOB_REPO:-$KIPI_REPO}"
JOB_WRAPPER="$RENDER_REPO/q-system/.q-system/scripts/kipi-job-pinned.sh"

render() {
  # sed with | as the delimiter: the path replacements contain /.
  sed -e "s|__KIPI_REPO__|$RENDER_REPO|g" -e "s|__ROOT__|$RENDER_REPO|g" -e "s|__HOME__|$HOME|g" -e "s|__USER__|$RENDER_USER|g" "$TEMPLATE" | wrap_pinned | set_process_type
}

# EVERY JOB SAYS WHAT KIND OF PROCESS IT IS (ASK-7444). A launchd job with no
# ProcessType is throttled, and so is one that says Standard. Measured 2026-12-23 at
# load 250, one 3 s busy loop: no key 0.056 and 0.089 of a core at priority 20,
# Standard 0.054, Interactive 0.929 and 0.940 at priority 31. The throttled queue jobs
# held the machine commit lock for over an hour each. Chief met this on 2026-12-04
# (ASK-6399, 197 s against 22 s for one step) and set the key in its own templates only.
# Set here, in the one renderer, so a new template cannot miss it. A template that names
# its own ProcessType keeps it; test-install-plist.sh lists those, each with a reason.
# This does not lift the founder limit of 2026-12-16 (verify-throttle.sh): one verify
# per machine and nice 15 both stay. The key is read with comments stripped, because a
# template comment that mentions it is not a setting.
set_process_type() {
  python3 -c '
import re, sys
text = sys.stdin.read()
if "<key>ProcessType</key>" not in re.sub(r"<!--.*?-->", "", text, flags=re.S):
    text, n = re.subn(r"</dict>(\s*</plist>\s*)$",
                      "  <key>ProcessType</key>\n  <string>Interactive</string>\n</dict>\\1", text)
    if n != 1:
        sys.exit("no closing </dict></plist>; cannot set ProcessType")
sys.stdout.write(text)
'
}

# A pinned job runs `/bin/bash <its tree>/.../kipi-job-pinned.sh <its own argv>`.
# A text edit, not plutil: --render-only runs on the Linux CI runner, which has no
# plutil, and plist-drift compares the installed job against this exact render. The
# ProgramArguments array must appear exactly once; a template with none is not a
# job and passes through.
wrap_pinned() {
  if [ -z "$JOB_REPO" ]; then cat; return; fi
  python3 -c '
import re, sys
text, wrapper = sys.stdin.read(), sys.argv[1]
found = list(re.finditer(r"<key>ProgramArguments</key>(\s*)<array>", text))
if len(found) > 1:
    sys.exit("ProgramArguments appears %d times; refusing to guess which one runs" % len(found))
if found:
    m = found[0]
    pad = "\n    "
    text = (text[:m.end()] + pad + "<string>/bin/bash</string>" + pad
            + "<string>%s</string>" % wrapper + text[m.end():])
sys.stdout.write(text)
' "$JOB_WRAPPER"
}

# A template that still carries a placeholder after substitution is a broken
# render, and launchd would accept it silently and fail at fire time. Fail loud.
#
# The pattern is the CLASS (__ANY_TOKEN__), not the four names this script
# substitutes. Measured 2026-09-07: an allowlist of known tokens passes any
# template written against a fifth spelling -- exactly how __ROOT__ went four weeks
# unnoticed. Catching the shape means a new token is a loud failure on the first
# run instead of a job that plutil accepts and launchd fails at fire time.
assert_rendered() {
  local rendered_file="$1"
  local left
  # `|| true` is load-bearing, not defensive noise. grep exits 1 when it matches
  # NOTHING, which here is the healthy case; under `set -e` the assignment then
  # killed the script with exit 1 and no message at all. Caught 2026-09-07 by the
  # reproducer going from 1 failing label to 13, which is what a guard that fires
  # on every input looks like from the outside.
  left="$(grep -o '__[A-Z][A-Z0-9_]*__' "$rendered_file" | sort -u | tr '\n' ' ' || true)"
  if [ -n "$left" ]; then
    echo "ERROR: unsubstituted placeholder remains in $rendered_file: $left" >&2
    exit 1
  fi
}

if [ -n "$RENDER_ONLY" ]; then
  mkdir -p "$(dirname "$RENDER_ONLY")"
  render > "$RENDER_ONLY"
  assert_rendered "$RENDER_ONLY"
  echo "rendered $LABEL -> $RENDER_ONLY (KIPI_REPO=$KIPI_REPO, runs from $RENDER_REPO)"
  exit 0
fi

PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/.config/kipi"

# THE JOB'S OWN CHECKOUT, created before the plist that names it (ASK-3966). LOCKED,
# because worktree-reaper.py removes a clean worktree that is already on origin/main
# once it has sat idle, which is exactly what a daily job's tree looks like between
# runs; the reaper keeps a locked one. FAIL CLOSED: a job is never installed pointing
# at a tree that does not exist, or one that has no wrapper to run.
if [ -n "$JOB_REPO" ]; then
  if [ ! -e "$JOB_REPO/.git" ]; then
    mkdir -p "$(dirname "$JOB_REPO")"
    git -C "$KIPI_REPO" fetch --quiet origin main 2>/dev/null || true
    if ! git -C "$KIPI_REPO" worktree add --quiet --detach --lock \
        --reason "pinned launchd job checkout for $LABEL (ASK-3966)" "$JOB_REPO" origin/main; then
      echo "REFUSED: could not create the pinned checkout $JOB_REPO for $LABEL; nothing installed" >&2
      exit 1
    fi
  fi
  if [ ! -f "$JOB_WRAPPER" ]; then
    echo "REFUSED: $JOB_WRAPPER is missing (is origin/main older than ASK-3966?); nothing installed" >&2
    exit 1
  fi
fi

# STAGE, VALIDATE, THEN MOVE. This used to render straight onto $PLIST and check
# afterwards, so a template that failed either check left the broken copy sitting in
# LaunchAgents -- and on a REinstall it had already overwritten a job that worked.
# The move is last, so a refusal leaves the machine exactly as it was.
STAGED="$(mktemp "${TMPDIR:-/tmp}/kipi-plist-XXXXXX")"
trap 'rm -f "$STAGED"' EXIT
render > "$STAGED"
assert_rendered "$STAGED"

# plutil is the only thing that proves the rendered XML is a loadable plist.
if command -v plutil >/dev/null 2>&1; then
  plutil -lint "$STAGED" >/dev/null
fi

# LOG DIRECTORIES EXIST BEFORE THE JOB DOES (ASK-7062). launchd opens
# StandardOutPath and StandardErrorPath itself and does not create a missing parent
# directory, so a job whose logs moved to ~/.local/state/kipi/<repo>/logs would fail
# to spawn on a fresh machine with nothing in its own log to say why. The paths are
# read from the staged render, so a template is the only place a log path is decided.
log_dirs="$(python3 -c 'import re,sys; [print(m) for m in re.findall(r"<key>Standard(?:Out|Error)Path</key>\s*<string>([^<]+)</string>", open(sys.argv[1]).read())]' "$STAGED")"
while IFS= read -r log_path; do
  [ -n "$log_path" ] && mkdir -p "$(dirname "$log_path")"
done <<EOF
$log_dirs
EOF
mv "$STAGED" "$PLIST"

UID_="$(id -u)"
# KIPI_LAUNCHCTL is a test seam only (test_lessons_daily_label.py runs --all in a
# tmp tree with a tmp HOME and must never bootstrap a real job); production
# never sets it.
"${KIPI_LAUNCHCTL:-launchctl}" bootout "gui/$UID_/$LABEL" 2>/dev/null || true
"${KIPI_LAUNCHCTL:-launchctl}" bootstrap "gui/$UID_" "$PLIST"
echo "installed $LABEL -> $PLIST (KIPI_REPO=$KIPI_REPO, runs from $RENDER_REPO)"
"${KIPI_LAUNCHCTL:-launchctl}" list | grep "$LABEL" || echo "  WARN: not loaded"
# A RELOAD RESTARTS THE 15 MINUTE CLOCK (ASK-7444). Reloaded at 11:56 AM on 2026-12-23, the
# dispatcher started no ticket until it was started by hand at 12:09. So it gets one plain start
# (never -k, which kills a run), and only while idle. No other job: a cleanup job or one that
# messages a person must not run because it was installed.
if [ "$LABEL" = "com.kipi.dispatch" ] \
   && "${KIPI_LAUNCHCTL:-launchctl}" list | awk -v l="$LABEL" '$3 == l && $1 == "-" { f = 1 } END { exit !f }'; then
  "${KIPI_LAUNCHCTL:-launchctl}" kickstart "gui/$UID_/$LABEL" || echo "  WARN: $LABEL was not started; its next run is one interval away"
fi
