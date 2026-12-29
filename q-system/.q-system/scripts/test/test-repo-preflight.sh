#!/usr/bin/env bash
# Reproducer for finding-8 (BLOCKER) and finding-9 of
# prd-terminal-state-redrive-2026-08-01.
#
# Pairs with: repo-preflight.sh, and fleet_candidates/rotation/pick_list/cursor_set
# in kipi-dispatch.sh.
#
# WHAT IS BEING PREVENTED
# -----------------------
# Exactly one dispatch job exists fleet-wide and it is bound to the kipi-system
# checkout, so 18 ready owner:sana issues across 14 projects are skipped as
# out-of-repo every cycle. The obvious fix -- let the dispatcher iterate the
# registry -- points an unattended loop that RUNS AGENTS, PUSHES BRANCHES AND ARMS
# AUTO-MERGE at client-d, client-c and client-b. Codex called opt-in plus a
# project filter inadequate for that, and it was right: opt-in says which repos a
# human MEANT to enter, it says nothing about whether entering one is SAFE right
# now. The preflight is the part that answers "safe right now".
#
# TWO PROPERTIES, AND BOTH ARE LOAD-BEARING
#   1. A repo failing ANY preflight item is ABSENT from the pick list (finding-8).
#   2. Selection is round-robin from a recorded cursor, so a repo that sorts LAST
#      is eventually picked even while an earlier repo always has work (finding-9).
#      "Lists ready issues from two repos" is explicitly NOT sufficient and is not
#      what this file asserts.
#
# WHY THE STUB IS A PATH STUB AND NOT AN ENV OVERRIDE. The preflight shells `gh`
# for branch protection and credentials. Giving it a KIPI_GH variable would have
# been convenient and would ALSO have been a documented way to defeat two checks
# by pointing them at /bin/true. There is no such variable; the test prepends a
# stub dir to PATH instead. Same for the preflight script path: the dispatcher
# hardcodes it off $REPO, so no variable can aim it at a script that always passes.
#
# NEVER A LIVE DATA PATH. Every repo here is a git repo built under mktemp, and the
# registry the dispatcher reads is a fixture. A test that enumerated the real
# instance-registry.json would be one bug away from entering a client repo, which
# is the exact thing under test.
set -uo pipefail

# COST, AND WHY THIS ENTRY CARRIES timeout_s=600 IN THE CAPABILITY MANIFEST
# (ASK-505). This suite builds a fleet of real git repos under mktemp, and that
# is the point -- see the fixture_git scar below. Measured on the founder's box
# 2026-08-08: 228.60s real / 39.05s user, rc=0, "48 passed, 0 failed".
#
# The manifest gave this entry NO timeout_s, so it inherited the gate's
# DEFAULT_TIMEOUT_S of 60 and was SIGKILLed at 60s on every run -- a green
# 48-case suite reported by the capability gate as `test-timeout`, i.e. a
# passing test indistinguishable from a broken one. It had never passed under
# the gate. If this ever times out again, measure it before touching the
# assertions: the cost is git fixture construction, so it tracks disk and load,
# not the number of cases.
#
# 600 is the manifest's TIMEOUT_MAX_S and this test needs the whole ceiling. The
# budgets across the manifest were set from one whole-population sweep (all 117
# declared tests, every one rc=0) at roughly 4x measured cost; at ~240s this is
# the most expensive test declared, so it gets the cap instead of 4x.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Derive the repo from the SCRIPT, never from $PWD -- a test that asks the checkout
# it happens to run in proves nothing about the caller (test-dispatch-stale-checkout
# learned this first).
REPO="$(cd "$HERE" && git rev-parse --show-toplevel)"
DISPATCH="$REPO/kipi-dispatch.sh"
PREFLIGHT="$REPO/q-system/.q-system/scripts/repo-preflight.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); echo "  PASS: $1"; }
bad() { FAIL=$((FAIL+1)); echo "  FAIL: $1"; }

[ -f "$DISPATCH" ] || { echo "no kipi-dispatch.sh at $DISPATCH"; exit 1; }

# --- STAGE 0: the defect, stated as a check that can fail --------------------
if [ ! -f "$PREFLIGHT" ]; then
  echo "  FAIL: THE DEFECT: no repo-preflight.sh exists, so a dispatcher that iterates"
  echo "        the registry would enter client-d / client-c / client-b with no"
  echo "        check on hooks, remote, branch protection,"
  echo "        credentials, dirty state or a kill switch."
  echo "-------- 0 passed, 1 failed --------"
  exit 1
fi
for fn in fleet_candidates rotation pick_list cursor_set cursor_get; do
  grep -q "^${fn}() {" "$DISPATCH" || {
    echo "  FAIL: THE DEFECT: kipi-dispatch.sh has no ${fn}() -- selection is still"
    echo "        single-repo and registry-order, so later client repos starve."
    echo "-------- 0 passed, 1 failed --------"
    exit 1
  }
done

# --- a stub gh on PATH -------------------------------------------------------
# Two knobs, both defaulting to the HEALTHY answer, so a fixture that fails a
# preflight item fails it because the test asked for that and not because the
# sandbox has no gh. A stub whose default is "broken" would make every case green
# for the wrong reason -- the accidental-shield failure.
STUBBIN="$WORK/stubbin"; mkdir -p "$STUBBIN"
cat > "$STUBBIN/gh" <<'STUB'
#!/usr/bin/env bash
case "$1 ${2:-}" in
  "auth status")
    [ "${STUB_GH_AUTH:-ok}" = "ok" ] || { echo "not logged in" >&2; exit 1; }
    echo "Logged in to github.com"; exit 0 ;;
esac
case "${*}" in
  *"/protection"*)
    # FOUR MODES, because the three failure shapes are NOT interchangeable and the
    # script used to collapse two of them into one sentence (ASK-755).
    case "${STUB_GH_PROTECTION:-ok}" in
      toothless)
        # Real protection object, no review and no check required.
        echo '{"url":"x","enforce_admins":{"enabled":false},"allow_force_pushes":{"enabled":false}}'; exit 0 ;;
      apierror)
        # EXACTLY what the real gh does on a refused request: the GitHub JSON
        # error body on STDOUT, its own line on stderr, non-zero exit. The
        # caller discards stderr, so STDOUT is all the script ever sees --
        # which is how a 403 got read as a protection object.
        echo '{"message":"Upgrade to GitHub Pro or make this repository public to enable this feature.","documentation_url":"https://docs.github.com/rest","status":"403"}'
        echo "gh: Upgrade to GitHub Pro (HTTP 403)" >&2
        exit 1 ;;
      # The reviews object is there on purpose: any review passed check 7 before.
      only=*) echo '{"required_pull_request_reviews":{"x":1},"required_status_checks":'"${STUB_GH_PROTECTION#only=}"'}'; exit 0 ;;
      ok) : ;;
      *) echo "Branch not protected" >&2; exit 1 ;;
    esac
    echo '{"required_pull_request_reviews":{"required_approving_review_count":1},"required_status_checks":{"strict":true,"contexts":["ci"]}}'; exit 0 ;;
  "repo view"*)
    [ "${STUB_GH_REPOVIEW:-ok}" = "ok" ] || { echo "could not resolve to a Repository" >&2; exit 1; }
    echo "assafkip/fixture"; exit 0 ;;
  "api repos/"*)
    [ "${STUB_GH_REPOVIEW:-ok}" = "ok" ] || { echo "Not Found" >&2; exit 1; }
    echo "main"; exit 0 ;;
esac
exit 0
STUB
chmod +x "$STUBBIN/gh"
export PATH="$STUBBIN:$PATH"

# --- fixture builder ---------------------------------------------------------
# A repo that passes EVERY item. Every failing fixture below is this one with
# exactly one thing broken, so a failure names one cause and not a pile.
SKEL_WORKER="$REPO/q-system/.q-system/scripts/linear-worker.sh"
# THE FIXTURE MODELS AN INSTANCE, SO IT IS BUILT FROM settings-template.json
# (ASK-755). The fleet updater renders every instance's .claude/settings.json from
# the TEMPLATE; the skeleton's own runtime settings.json is what the skeleton runs
# ON ITSELF and it deliberately carries hooks that never ship. Cloning the runtime
# file built a "compliant instance" no real instance can ever be -- it carried
# settings-template-sync-check.py (SKELETON_ONLY by that script's own design) and
# lacked instance-automation-guard.py (FLEET_ONLY). Both errors pointed the same
# way: the control fixture was easier to satisfy than the fleet, so the gate looked
# green here and was unsatisfiable everywhere.
SKEL_SETTINGS="$REPO/settings-template.json"
[ -f "$SKEL_SETTINGS" ] || SKEL_SETTINGS="$REPO/.claude/settings.json"

# EVERY fixture git mutation goes through here. THE SCAR, and it is this file's
# own: before make_good_repo's `local` bug was fixed it returned an EMPTY path,
# and `cd ""` SUCCEEDS in bash -- it is a no-op, not an error. So
# `( cd "$RM" && git remote set-url origin ... )` ran against the LIVE CHECKOUT
# and rewrote this repo's origin to a fixture URL. Worktrees share .git/config,
# so it broke the main checkout too, and it surfaced as a confusing "Repository
# not found" on push long after the test had gone green.
#
# A test must never touch a live data path. One chokepoint that refuses an empty
# path or the real repo is how that becomes impossible rather than remembered.
fixture_git() {
  local d="$1"; shift
  case "$d" in
    ""|"$REPO"|"$REPO"/*)
      echo "FATAL: fixture_git refused a live or empty path: '$d'" >&2; exit 1 ;;
  esac
  [ -d "$d/.git" ] || { echo "FATAL: fixture_git: '$d' is not a fixture repo" >&2; exit 1; }
  git -C "$d" "$@"
}

# Copy every hook script the skeleton actually wires into a fixture. THE FIXTURE
# WAS THE BUG: it used to copy settings.json alone, so the "all-green" repo named
# guards it did not have -- and codex used that fixture as the proof that basename
# comparison was hollow. A control repo has to be genuinely compliant, or every
# refusal measured against it is measuring the wrong thing.
#
# THE FIXTURE MUST WALK THE SKELETON THE SAME WAY THE GATE DOES (sp-505140ae).
# repo-preflight.sh grew a _shipping() filter in ASK-798 so a guard resolves to a
# path an instance could actually have; this builder kept the old walk -- `/.git`
# filtered, first os.walk hit, `break`. In a checkout holding PR-review scratch
# dirs the two disagree: the builder writes .pr31rev/r2/tree/.../audhd-lint.py and
# the gate looks only at the shipped path, so the CONTROL repo reads as absent.
#
# Measured 2026-08-14 in the primary checkout at 1830a72e: 60 passed / 10 failed,
# every failure the same "absent=audhd-lint.py/auto-commit.py/auto-update.sh/..."
# string -- and those names are exactly the guards whose first walk hit lands in
# .pr31rev/ and .pr25rev/. The same commit in a clean worktree passes 70/70,
# because a clean tree has no scratch dirs for the walk to find first. CI clones
# clean, so CI is structurally blind to this and can never catch it.
#
# NOT A LOOSENING. Case 17's "noguards" fixture still builds a repo with no guard
# files at all and is still REFUSED, which is what proves the gate kept its teeth.
# This only stops the compliant fixture from being non-compliant by accident.
# Copies EVERY shipping hit, not hits[0], because the gate accepts the guard if
# ANY resolved path exists -- matching that removes the tie-break as a variable.
copy_guards() {
  python3 - "$SKEL_SETTINGS" "$REPO" "$1" <<'GPY'
import json, os, re, shutil, sys
settings, skel, dst = sys.argv[1], sys.argv[2], sys.argv[3]
hooks = json.load(open(settings)).get("hooks", {})
names = set()
for arr in hooks.values():
    for m in arr or []:
        for hk in m.get("hooks", []) or []:
            names |= set(re.findall(r"[\w.-]+\.(?:py|sh)", hk.get("command", "") or ""))

# Kept byte-identical in intent to repo-preflight.sh's _shipping(). If that list
# changes, this one changes with it or the control fixture silently rots again.
SKIP_DIRS = {'.git', 'node_modules', '__pycache__', '.venv', '.pytest_cache',
             'template-repo', 'worktrees'}


def _shipping(dirname):
    if dirname in SKIP_DIRS:
        return False
    for junk in ('.pr', '.wt-', '.fable-wt', '.sana-tmp'):
        if dirname.startswith(junk):
            return False
    return True


for rel in sorted(names):
    for base, dirs, files in os.walk(skel):
        dirs[:] = [d for d in dirs if _shipping(d)]
        if rel not in files:
            continue
        r = os.path.relpath(os.path.join(base, rel), skel)
        t = os.path.join(dst, r)
        os.makedirs(os.path.dirname(t), exist_ok=True)
        shutil.copy2(os.path.join(base, rel), t)
GPY
}

make_good_repo() {
  # TWO `local` LINES, NOT ONE. `local name="$1" dir="$WORK/$name"` expands every
  # word before it assigns any of them, so $name is still unbound when $dir is
  # built -- under `set -u` the function aborts and returns an EMPTY path. Every
  # fixture then pointed at "", the registry rows were dropped as pathless, and the
  # round-robin and mutation cases passed while testing nothing at all.
  local name="$1"
  local dir="$WORK/$name"
  [ -n "$name" ] && [ -n "$WORK" ] || { echo "FATAL: make_good_repo got an empty name/WORK" >&2; exit 1; }
  mkdir -p "$dir/q-system/.q-system/scripts" "$dir/.claude"
  cp "$SKEL_WORKER" "$dir/q-system/.q-system/scripts/linear-worker.sh"
  cp "$SKEL_SETTINGS" "$dir/.claude/settings.json"
  # $2 = "noguards" builds the deliberately non-compliant shape for case 17.
  [ "${2:-}" = "noguards" ] || copy_guards "$dir"
  git init -q -b main "$dir"
  ( git -C "$dir" config user.email t@e.com
    git -C "$dir" config user.name t
    git -C "$dir" add -A
    git -C "$dir" commit -qm init
    git -C "$dir" remote add origin "https://github.com/assafkip/$name.git" ) >/dev/null 2>&1
  printf '%s' "$dir"
}

# Exit 0 = the repo may be entered. Any non-zero = refuse.
run_preflight() { bash "$PREFLIGHT" "$1" "${2:-https://github.com/assafkip/$(basename "$1").git}" 2>&1; }
pf_rc() { bash "$PREFLIGHT" "$1" "${2:-https://github.com/assafkip/$(basename "$1").git}" >/dev/null 2>&1; echo $?; }

echo "== 1. the control: a repo that passes every item is ACCEPTED =="
# THIS CASE IS THE POINT OF THE WHOLE STUB DESIGN. If it fails, every "refused"
# assertion below is green for the wrong reason and proves nothing.
GOOD="$(make_good_repo good)"
OUT="$(run_preflight "$GOOD")"
if [ "$(pf_rc "$GOOD")" = "0" ]; then
  ok "an all-green repo passes preflight (so the refusals below mean something)"
else
  bad "the all-green control was REFUSED, so every refusal below is unproven: $OUT"
fi

echo
echo "== 2. each item refuses ON ITS OWN, and names itself =="
# One fixture per item. The assertion is not just "refused" but "refused NAMING
# this check" -- a preflight that refuses everything with one generic message is
# useless to whoever has to fix the repo.

# 2a. kill switch
KS="$(make_good_repo killswitch)"; : > "$KS/.kipi-no-dispatch"
OUT="$(run_preflight "$KS")"
{ [ "$(pf_rc "$KS")" != "0" ] && grep -q 'kill-switch' <<<"$OUT"; } \
  && ok "kill-switch: a .kipi-no-dispatch file refuses the repo by name" \
  || bad "kill-switch did not refuse or did not name itself: $OUT"
# The kill switch is the ONLY FAIL line, even on a repo that would fail another
# check. dispatch-refusals.py drops a whole kill-switch tick on that promise; if
# the kill switch ever joined the other FAIL lines, a real fault sharing the tick
# would lose its 12h clock there (PR #681 r2). A wrong pin makes `remote` fail.
OUT="$(run_preflight "$KS" "https://github.com/assafkip/not-killswitch.git")"
{ [ "$(printf '%s\n' "$OUT" | grep -c '^FAIL ')" = "1" ] && grep -q '^FAIL kill-switch:' <<<"$OUT"; } \
  && ok "kill-switch: it short-circuits, so it is the only FAIL line even with a wrong pin" \
  || bad "kill-switch is not the only FAIL line, so dispatch-refusals.py would drop a real fault: $OUT"
# THE LINE NAMES ITS SOURCE (ASK-7759). From 10:51 PM PT 12-20 to 1:07 AM 12-21
# this file sat in all 9 non-home repos, 225 refusal lines, and nothing said who
# set it: the pacer, its only writer in the repo, logged 0 switches. The FAIL line
# now carries the file's first line and its modified time, so the next one is
# traceable. Still one FAIL line, still a refusal.
printf 'hold for the migration, set by hand\nsecond line\n' > "$KS/.kipi-no-dispatch"
TZ=UTC touch -t 202612210651.07 "$KS/.kipi-no-dispatch"
OUT="$(run_preflight "$KS")"
{ [ "$(pf_rc "$KS")" != "0" ] && [ "$(printf '%s\n' "$OUT" | grep -c '^FAIL ')" = "1" ] \
    && grep -q '^FAIL kill-switch:.*first line "hold for the migration, set by hand"' <<<"$OUT" \
    && grep -q '^FAIL kill-switch:.*modified 2026-12-21T06:51:07Z' <<<"$OUT"; } \
  && ok "kill-switch: the FAIL line carries the file's first line and its modified time" \
  || bad "kill-switch line does not name its source (first line and mtime): $OUT"
: > "$KS/.kipi-no-dispatch"
OUT="$(run_preflight "$KS")"
grep -q '^FAIL kill-switch:.*first line (empty)' <<<"$OUT" \
  && ok "kill-switch: an empty file says so on the FAIL line" \
  || bad "an empty kill-switch file is not named as empty: $OUT"

# 2b. control-code is RETIRED (ASK-3526), so the target's worker copy is never a
# reason to refuse. The dispatcher runs the pinned skeleton's worker against
# --repo; the target's copy never executes. Hashing it refused both opted-in
# repos from 2026-10-25 (one worker change, #544), a fleet gone dark for a file
# nobody runs. Both shapes must be ACCEPTED: a copy that drifted, and a repo that
# carries no copy at all. No repo names here: this file ships to every instance.
CC="$(make_good_repo controlcode)"
echo '# drifted' >> "$CC/q-system/.q-system/scripts/linear-worker.sh"
fixture_git "$CC" commit -qam drift >/dev/null 2>&1
OUT="$(run_preflight "$CC")"
{ [ "$(pf_rc "$CC")" = "0" ] && ! grep -q 'control-code' <<<"$OUT"; } \
  && ok "control-code retired: a drifted worker copy in the target is ACCEPTED" \
  || bad "a drifted worker copy, which never executes, still refuses the repo: $OUT"
CN="$(make_good_repo noworker)"
fixture_git "$CN" rm -q q-system/.q-system/scripts/linear-worker.sh >/dev/null 2>&1
fixture_git "$CN" commit -qm noworker >/dev/null 2>&1
OUT="$(run_preflight "$CN")"
{ [ "$(pf_rc "$CN")" = "0" ] && ! grep -q 'control-code' <<<"$OUT"; } \
  && ok "control-code retired: a target with NO worker copy is ACCEPTED" \
  || bad "a target without a worker copy still refuses, on a file the dispatcher never runs: $OUT"

# 2c. hook presence
HK="$(make_good_repo hooks)"
echo '{}' > "$HK/.claude/settings.json"
fixture_git "$HK" commit -qam strip >/dev/null 2>&1
OUT="$(run_preflight "$HK")"
{ [ "$(pf_rc "$HK")" != "0" ] && grep -q 'hooks' <<<"$OUT"; } \
  && ok "hooks: a repo missing the skeleton's hook events refuses by name" \
  || bad "missing hooks did not refuse or did not name itself: $OUT"

# 2d. remote identity: origin is not the remote the registry pinned. This is the
# check that stops a mis-typed or re-pointed registry row pushing an agent's branch
# to somebody else's GitHub repo.
RM="$(make_good_repo remote)"
fixture_git "$RM" remote set-url origin https://github.com/someone-else/other.git >/dev/null 2>&1
OUT="$(run_preflight "$RM")"
{ [ "$(pf_rc "$RM")" != "0" ] && grep -q 'remote' <<<"$OUT"; } \
  && ok "remote: an origin that differs from the pinned remote refuses by name" \
  || bad "remote mismatch did not refuse or did not name itself: $OUT"

# 2e. remote identity with NO pin at all. An undeclared remote must refuse, not
# default to trusting whatever origin happens to say.
OUT="$(bash "$PREFLIGHT" "$GOOD" "" 2>&1)"
RC=$(bash "$PREFLIGHT" "$GOOD" "" >/dev/null 2>&1; echo $?)
{ [ "$RC" != "0" ] && grep -q 'remote' <<<"$OUT"; } \
  && ok "remote: a registry row with no pinned remote refuses (absence is not consent)" \
  || bad "an unpinned remote was accepted, so any origin would be trusted: $OUT"

# 2f. branch protection
OUT="$(STUB_GH_PROTECTION=broken run_preflight "$GOOD")"
RC=$(STUB_GH_PROTECTION=broken bash "$PREFLIGHT" "$GOOD" "https://github.com/assafkip/good.git" >/dev/null 2>&1; echo $?)
{ [ "$RC" != "0" ] && grep -q 'branch-protection' <<<"$OUT"; } \
  && ok "branch-protection: an unprotected default branch refuses by name" \
  || bad "an unprotected branch was accepted -- auto-merge would land unreviewed code: $OUT"

# 2g. credentials
OUT="$(STUB_GH_AUTH=broken run_preflight "$GOOD")"
RC=$(STUB_GH_AUTH=broken bash "$PREFLIGHT" "$GOOD" "https://github.com/assafkip/good.git" >/dev/null 2>&1; echo $?)
{ [ "$RC" != "0" ] && grep -q 'credentials' <<<"$OUT"; } \
  && ok "credentials: a broken gh auth refuses by name" \
  || bad "broken credentials were accepted: $OUT"

# 2h. dirty working tree: RETIRED as a refusal (ASK-3526). Uncommitted work in the
# main checkout belongs to a human, and it still cannot reach an agent: the worker
# cuts every issue tree from origin with `git worktree add` and never checks out,
# merges, resets, stashes or commits in the target's main checkout. The guarantee
# moved from a refusal to the structural assertion below, which fails if any
# mutating git verb is ever aimed at $TARGET_REPO. The founder's live repos always
# carry uncommitted output, so the refusal kept them out permanently.
DT="$(make_good_repo wipwork)"; echo "someones work in progress" > "$DT/notes.txt"
OUT="$(run_preflight "$DT")"
{ [ "$(pf_rc "$DT")" = "0" ] && [ -f "$DT/notes.txt" ]; } \
  && ok "an uncommitted working tree no longer refuses, and the human's file is untouched" \
  || bad "a working tree with uncommitted work is still refused: $OUT"
NG="$WORK/not-a-repo"; mkdir -p "$NG"
OUT="$(run_preflight "$NG")"
{ [ "$(pf_rc "$NG")" != "0" ] && grep -q '^FAIL git:' <<<"$OUT"; } \
  && ok "a path that is not a git repository still refuses, by name" \
  || bad "a non-repo path was not refused as git: $OUT"

# THE GUARANTEE THAT REPLACED THE DIRTY REFUSAL. Every git command the worker and
# converge aim at the target repo must be one that cannot touch its working tree.
# Allowlist, not denylist: a verb nobody thought of is refused by default.
# Comment lines are dropped first, so a comment naming a forbidden verb does not
# fail the scan; quoted, unquoted and braced spellings all count (PR #579 review).
# log, diff and cat-file read; commit-tree and push write objects and the remote's branch, never
# the checkout, its index or its branches (cut_too_big, ASK-4617).
target_git_verbs() {
  grep -hvE '^[[:space:]]*#' "$@" \
    | grep -oE 'git -C "?\$\{?TARGET_REPO\}?"? [a-z-]+' | awk '{print $NF}' | sort -u
}
# Spelled out, not $WORKER: that variable is set further down, in case 11.
W2H="$REPO/q-system/.q-system/scripts/linear-worker.sh"
BADVERBS="$(target_git_verbs "$W2H" "$REPO/q-system/.q-system/scripts/converge.sh" | grep -vxE 'fetch|worktree|rev-parse|ls-remote|log|diff|cat-file|commit-tree|push' || true)"
[ -z "$BADVERBS" ] \
  && ok "the worker and converge only fetch, push, add worktrees and read in the target repo (ls-remote reads the remote's HEAD, ASK-3550)" \
  || bad "a mutating git verb is aimed at the target's main checkout: $BADVERBS"
# POSITIVE CONTROL (PR #579 review): an empty scan also comes from a wrong path or
# a missing file, which would read as "no mutating verb". The real files must show
# the verbs they are known to use.
KNOWN="$(target_git_verbs "$W2H" "$REPO/q-system/.q-system/scripts/converge.sh" | tr '\n' ' ')"
case "$KNOWN" in
  *fetch*worktree*) ok "positive control: the scan reads the real files (verbs seen: $KNOWN)" ;;
  *) bad "the scan found no known verbs, so it is not reading the worker and converge: '$KNOWN'" ;;
esac
# receipt_tree (converge.sh) feeds add/commit/reset, so it must never return the
# MAIN checkout, even when a human has the issue branch checked out there.
RT="$WORK/rt-main"; git init -q -b sana/ASK-1 "$RT"
( cd "$RT" && git -c user.email=t@e -c user.name=t commit -q --allow-empty -m init \
  && git branch -q other && git worktree add -q "$WORK/rt-wt" other ) >/dev/null 2>&1
RTH="$WORK/rt.sh"
{ awk '/^receipt_tree\(\) \{/,/^\}/' "$REPO/q-system/.q-system/scripts/converge.sh"; } > "$RTH"
R_MAIN="$(TARGET_REPO="$RT" bash -c '. "$1"; receipt_tree sana/ASK-1' _ "$RTH")"
R_WT="$(TARGET_REPO="$RT" bash -c '. "$1"; receipt_tree other' _ "$RTH")"
[ -z "$R_MAIN" ] \
  && ok "receipt_tree never returns the main checkout, even on the issue branch" \
  || bad "receipt_tree returned the main checkout ($R_MAIN), so converge could commit and reset in a human's tree"
case "$R_WT" in
  *rt-wt) ok "receipt_tree still finds a real issue worktree" ;;
  *) bad "receipt_tree no longer finds the issue worktree (got '$R_WT')" ;;
esac
# Negative self-test: the same scan over a copy carrying one checkout line must fire.
MUTW="$WORK/worker-mutant.sh"; cp "$W2H" "$MUTW"
echo 'git -C "$TARGET_REPO" checkout -q main' >> "$MUTW"
echo 'git -C "${TARGET_REPO}" stash' >> "$MUTW"
echo '# git -C "$TARGET_REPO" reset is only a comment' >> "$MUTW"
MV="$(target_git_verbs "$MUTW" | tr '\n' ' ')"
case "$MV" in *checkout*stash*) true ;; *) false ;; esac && ! grep -qw reset <<<"$MV" \
  && ok "negative self-test: the scan catches a planted checkout and a braced stash, and skips a comment" \
  || bad "the scan missed a planted mutation or read a comment (saw: $MV), so the guarantee above proves nothing"
# The one allowed form is the path canonicalizer, a subshell that only runs pwd.
grep -nE '^[^#]*\bcd "?\$TARGET_REPO' "$W2H" "$REPO/q-system/.q-system/scripts/converge.sh" \
    | grep -vF '$(cd "$TARGET_REPO" && pwd)' \
  && bad "a cd into the target's main checkout exists" \
  || ok "nothing cds into the target's main checkout"

echo
echo "== 3. the preflight FAILS CLOSED, which is the opposite of stale_check =="
# stale_check deliberately fails OPEN (a network blip must not wedge the loop).
# This one must fail CLOSED: it guards a client repo, and "I could not tell whether
# the branch is protected" is not permission to push to it. Both postures are
# correct for their own job and the difference is the thing to keep straight.
NOGH="$WORK/nogh"; mkdir -p "$NOGH"
cat > "$NOGH/gh" <<'NOGHSTUB'
#!/usr/bin/env bash
echo "gh: command failed" >&2; exit 127
NOGHSTUB
chmod +x "$NOGH/gh"
RC=$(PATH="$NOGH:$PATH" bash "$PREFLIGHT" "$GOOD" "https://github.com/assafkip/good.git" >/dev/null 2>&1; echo $?)
[ "$RC" != "0" ] \
  && ok "an unanswerable preflight REFUSES (fail closed), unlike stale_check" \
  || bad "THE DEFECT: could not reach gh and entered the repo anyway"

# A missing preflight SCRIPT must also refuse, not silently allow. This is the
# hole an operator creates by moving the file.
echo

echo "== 4. finding-8: a repo failing ONE item is ABSENT from the pick list =="
# This is the issue's bypass_check, end to end through the dispatcher rather than
# through the preflight in isolation.
mk_registry() {
  # $1 = output path, then name:path:enabled triples
  local out="$1"; shift
  python3 - "$out" "$@" <<'PY'
import json, sys
out, rows = sys.argv[1], sys.argv[2:]
inst = []
for r in rows:
    name, path, enabled = r.split("|")
    e = {"name": name, "path": path, "has_git": True}
    if enabled != "absent":
        e["dispatch"] = {"enabled": enabled == "true",
                         "expected_remote": "https://github.com/assafkip/%s.git" % name}
    inst.append(e)
json.dump({"skeleton": {"path": "/nonexistent"}, "instances": inst}, open(out, "w"), indent=2)
PY
}

# Drive the dispatcher's selection functions directly. Running the whole script
# would reach Linear and could dispatch REAL work.
HARNESS="$WORK/select.sh"
{
  echo 'set -uo pipefail'
  echo 'say() { printf "SAY %s\n" "$*" >&2; }'
  echo "REPO=\"$REPO\""
  echo "PREFLIGHT=\"$PREFLIGHT\""
  awk '/^cursor_get\(\) \{/,/^\}/'       "$DISPATCH"
  awk '/^cursor_set\(\) \{/,/^\}/'       "$DISPATCH"
  awk '/^fleet_candidates\(\) \{/,/^\}/' "$DISPATCH"
  awk '/^rotation\(\) \{/,/^\}/'         "$DISPATCH"
  awk '/^pick_list\(\) \{/,/^\}/'        "$DISPATCH"
  echo 'pick_list'
} > "$HARNESS"

BAD_ONE="$(make_good_repo badone)"; : > "$BAD_ONE/.kipi-no-dispatch"
OKREPO="$(make_good_repo okrepo)"
REG1="$WORK/reg1.json"
mk_registry "$REG1" "badone|$BAD_ONE|true" "okrepo|$OKREPO|true"

CURS="$WORK/cursor1"
PICKS="$(KIPI_DISPATCH_REGISTRY="$REG1" KIPI_DISPATCH_CURSOR="$CURS" bash "$HARNESS" 2>/dev/null)"
if grep -q 'okrepo' <<<"$PICKS"; then
  ok "a repo passing preflight IS in the pick list"
else
  bad "the healthy repo never reached the pick list, so the absence below is meaningless"
fi
if grep -q 'badone' <<<"$PICKS"; then
  bad "THE DEFECT (finding-8): a repo failing a preflight item is in the pick list"
else
  ok "a repo failing ONE preflight item is ABSENT from the dry-run pick list"
fi

echo
echo "== 5. opt-in is DEFAULT OFF =="
OFFREPO="$(make_good_repo offrepo)"
ABSREPO="$(make_good_repo absrepo)"
REG2="$WORK/reg2.json"
mk_registry "$REG2" "offrepo|$OFFREPO|false" "absrepo|$ABSREPO|absent" "okrepo|$OKREPO|true"
PICKS2="$(KIPI_DISPATCH_REGISTRY="$REG2" KIPI_DISPATCH_CURSOR="$WORK/cursor2" bash "$HARNESS" 2>/dev/null)"
grep -q 'offrepo' <<<"$PICKS2" \
  && bad "a repo with dispatch.enabled=false was entered" \
  || ok "dispatch.enabled=false is never entered"
grep -q 'absrepo' <<<"$PICKS2" \
  && bad "THE DEFECT: a repo with NO dispatch key was entered -- default is not off" \
  || ok "a registry entry with no dispatch key is never entered (default OFF)"

echo
echo "== 6. finding-9: the repo that sorts LAST is eventually picked =="
# The starvation shape, concretely: home always has work. Under registry-order
# scanning the head of the list is home on every single cycle and zzz-last is never
# reached -- not "reached late", NEVER. So the assertion is that zzz-last becomes
# the HEAD of the pick list within one full rotation.
A="$(make_good_repo aaa-first)"; M="$(make_good_repo mmm-middle)"; Z="$(make_good_repo zzz-last)"
REG3="$WORK/reg3.json"
mk_registry "$REG3" "aaa-first|$A|true" "mmm-middle|$M|true" "zzz-last|$Z|true"
CURS3="$WORK/cursor3"

# One cycle = read the pick list, take the head, record it as picked.
cycle() {
  local head
  head="$(KIPI_DISPATCH_REGISTRY="$REG3" KIPI_DISPATCH_CURSOR="$CURS3" bash "$HARNESS" 2>/dev/null | head -1 | cut -f1)"
  [ -n "$head" ] || return 1
  ( set -uo pipefail
    say() { :; }
    REPO="$REPO"
    # shellcheck disable=SC1090
    source /dev/stdin <<CS
$(awk '/^cursor_set\(\) \{/,/^\}/' "$DISPATCH")
CS
    KIPI_DISPATCH_CURSOR="$CURS3" cursor_set "$head" )
  printf '%s' "$head"
}
SEQ=""
for _ in 1 2 3 4 5; do SEQ="$SEQ $(cycle)"; done
echo "  cycles picked:$SEQ"
case "$SEQ" in
  *zzz-last*) ok "the LAST-sorting repo is picked within a rotation (round-robin holds)" ;;
  *) bad "THE DEFECT (finding-9): zzz-last never became the head -- later repos starve:$SEQ" ;;
esac
# Fairness, not just eventual reachability: no repo may be picked twice before
# every other has been picked once.
UNIQ="$(printf '%s\n' $SEQ | sort -u | grep -c .)"
[ "$UNIQ" -ge 4 ] \
  && ok "a full rotation offers every candidate a turn ($UNIQ distinct in 5 cycles)" \
  || bad "only $UNIQ distinct repos in 5 cycles -- the cursor is not rotating"

echo
echo "== 7. a repo that FAILS preflight is skipped by the rotation, not blocking it =="
# A refused repo must not consume the turn and stall the rotation behind it.
BLK="$(make_good_repo blocked-repo)"; : > "$BLK/.kipi-no-dispatch"
# A REPO OF ITS OWN, named to match its pinned remote. Reusing zzz-last here under
# the name "zzz-after" would have failed the REMOTE check, so the rotation would
# have looked stalled for the wrong reason and this case would have accused the
# cursor of a bug the preflight actually caused.
AFT="$(make_good_repo zzz-after)"
REG4="$WORK/reg4.json"
mk_registry "$REG4" "blocked-repo|$BLK|true" "zzz-after|$AFT|true"
PICKS4="$(KIPI_DISPATCH_REGISTRY="$REG4" KIPI_DISPATCH_CURSOR="$WORK/cursor4" bash "$HARNESS" 2>/dev/null)"
grep -q 'zzz-after' <<<"$PICKS4" \
  && ok "a refused repo is skipped over, not a wall the rotation stops at" \
  || bad "the rotation stalled behind a refused repo: $PICKS4"

echo
echo "== 8. NO flag, env var, or registry field skips the preflight =="
# Structural, not a phrase hunt. The dispatcher must call the preflight from exactly
# one place, and that call must not sit behind a conditional that any input can make
# false. A skippable safety gate on a client repo is worse than none, because it
# reads as protection.
CALLS="$(grep -c 'bash "\$PREFLIGHT"' "$DISPATCH" || true)"
[ "${CALLS:-0}" -eq 1 ] \
  && ok "the preflight is invoked from exactly one call-site ($CALLS)" \
  || bad "the preflight has $CALLS call-sites -- one of them can drift from the others"
# The preflight path is hardcoded off $REPO. A variable here would let an operator
# aim the gate at /bin/true and keep every log line looking identical.
grep -qE '^PREFLIGHT="\$REPO/' "$DISPATCH" \
  && ok "the preflight path is hardcoded off \$REPO, not overridable" \
  || bad "the preflight path is env-overridable, which is a documented bypass"
grep -nE 'KIPI_(SKIP|NO)_PREFLIGHT|skip_preflight|--no-preflight|force_dispatch' "$DISPATCH" \
  && bad "a preflight skip switch exists in the dispatcher" \
  || ok "no skip switch exists in the dispatcher"
# A registry row must not be able to declare itself exempt.
python3 - "$DISPATCH" <<'PY' && ok "no registry field is read as a preflight exemption" || bad "a registry field can exempt a repo from preflight"
import re, sys
src = open(sys.argv[1]).read()
sys.exit(1 if re.search(r'(exempt|trusted|skip_preflight|no_preflight)', src, re.I) else 0)
PY

echo
echo "== 9. the cursor has ONE writer (finding-12: no read-then-write race) =="
# attempts-ledger.py exists because a read-then-write from two processes loses an
# update. The cursor must not recreate that: every mutation goes through cursor_set,
# and cursor_set takes an atomic lock and renames into place.
# A line that MAKES the cursor's content: a redirect straight into it, or the
# rename that swaps a temp file into place. The temp write itself is deliberately
# not counted -- writing "$CURSOR_FILE.tmp.$$" is not publishing a cursor value,
# and counting it would let a 0-vs-0 comparison pass this case with no chokepoint
# at all. (Caught here: the first version of this assertion did exactly that.)
WRITE_PAT='(> *"\$CURSOR_FILE"|mv .*"\$CURSOR_FILE")'
awk '/^cursor_set\(\) \{/,/^\}/' "$DISPATCH" > "$WORK/cs.txt"
OUTSIDE="$(grep -cE "$WRITE_PAT" "$DISPATCH" || true)"
INSIDE_N="$(grep -cE "$WRITE_PAT" "$WORK/cs.txt" || true)"
[ "${INSIDE_N:-0}" -ge 1 ] \
  && ok "cursor_set is the writer chokepoint ($INSIDE_N publishing write)" \
  || bad "cursor_set never publishes the cursor -- the chokepoint is somewhere else"
[ "${OUTSIDE:-0}" -eq "${INSIDE_N:-0}" ] \
  && ok "every write to the cursor file is inside cursor_set ($OUTSIDE total)" \
  || bad "THE DEFECT (finding-12): $OUTSIDE writes to the cursor, only $INSIDE_N inside cursor_set"
# cursor_set deliberately holds NO lock of its own now: turn_lock covers the whole
# read-select-advance, and the old inner lock could be orphaned by a killed
# dispatcher and then wedge rotation forever with nothing to reap it.
grep -q 'mkdir "$lock"' "$WORK/cs.txt" \
  && bad "cursor_set took its own lock again -- an orphaned one wedges rotation forever" \
  || ok "cursor_set holds no redundant inner lock (the turn lock is the transaction)"
grep -qE 'mv .*"\$CURSOR_FILE"' "$WORK/cs.txt" \
  && ok "cursor_set publishes by rename, so no reader sees a half-written name" \
  || bad "cursor_set truncates in place; a concurrent read can see a partial value"

echo
echo "== 10. MUTATION: delete the preflight call and case 4 must go RED =="
# A green test that stays green with the safety code removed is decorative. This
# proves the pick-list assertion is actually driven by the preflight and not by
# some incidental property of the fixtures.
MUT="$WORK/mutant-dispatch.sh"
sed 's|bash "$PREFLIGHT"|true "$PREFLIGHT"|' "$DISPATCH" > "$MUT"
if cmp -s "$MUT" "$DISPATCH"; then
  bad "the mutation changed nothing -- the mutant is not a mutant, so this proves nothing"
else
  MUTH="$WORK/select-mutant.sh"
  {
    echo 'set -uo pipefail'
    echo 'say() { printf "SAY %s\n" "$*" >&2; }'
    echo "REPO=\"$REPO\""
    echo "PREFLIGHT=\"$PREFLIGHT\""
    awk '/^cursor_get\(\) \{/,/^\}/'       "$MUT"
    awk '/^cursor_set\(\) \{/,/^\}/'       "$MUT"
    awk '/^fleet_candidates\(\) \{/,/^\}/' "$MUT"
    awk '/^rotation\(\) \{/,/^\}/'         "$MUT"
    awk '/^pick_list\(\) \{/,/^\}/'        "$MUT"
    echo 'pick_list'
  } > "$MUTH"
  MPICKS="$(KIPI_DISPATCH_REGISTRY="$REG1" KIPI_DISPATCH_CURSOR="$WORK/cursorM" bash "$MUTH" 2>/dev/null)"
  if grep -q 'badone' <<<"$MPICKS"; then
    ok "with the preflight call removed the refused repo REAPPEARS -- the gate is load-bearing"
  else
    bad "the mutant still excluded the bad repo, so case 4 is not driven by the preflight"
  fi
fi

echo
echo "== 11. the worker accepts --repo and AIMS AT IT (codex finding-1) =="
# A rotation that reaches an opted-in repo and then skips it does not make the 18
# out-of-repo issues pickable, which is this issue's stated outcome. Codex called
# it as a blocker: no external repo was ever dispatched.
#
# DRIVEN, NOT GREPPED. The worker stops with exit 9 the moment `git fetch` fails
# against its target, BEFORE it reaches Linear or cuts a worktree. Pointing a
# fixture at a nonexistent origin therefore proves which path --repo actually
# aimed the run at, using the worker's own control flow, with no network and no
# live data path touched.
WORKER="$REPO/q-system/.q-system/scripts/linear-worker.sh"
NOTIFY_STUB="$WORK/notify.sh"
cat > "$NOTIFY_STUB" <<NOTIFYEOF
#!/usr/bin/env bash
printf 'NOTIFY-STUB: %s\n' "\$*" >> "$WORK/notify.log"
NOTIFYEOF
chmod +x "$NOTIFY_STUB"
# KIPI_NOTIFY AND KIPI_STATE_DIR ARE BOTH MANDATORY HERE. The worker pages on the
# INFRA stop and appends to $HOME/.config/kipi/linear-worker.log. Three tests
# leaked real Slack pages to the founder on 2026-08-01 and PR #54 exists to close
# that class; this is not adding a fourth, and it is not writing the live log.
TGT="$(make_good_repo targetrepo)"
fixture_git "$TGT" remote set-url origin "$WORK/definitely-not-here.git" >/dev/null 2>&1
run_worker() {
  KIPI_NOTIFY="$NOTIFY_STUB" KIPI_STATE_DIR="$WORK/wstate" \
    bash "$WORKER" "$@" 2>&1
}
WOUT="$(run_worker --repo "$TGT")"; WRC=$?
if grep -q 'unknown arg: --repo' <<<"$WOUT"; then
  bad "THE DEFECT (finding-1): the worker rejects --repo, so no opted-in repo can be entered"
else
  ok "the worker accepts a --repo argument"
fi
if [ "$WRC" -eq 9 ] && grep -qF "$TGT" <<<"$WOUT"; then
  ok "--repo aims the run at the TARGET repo (stopped at its fetch, naming it)"
else
  bad "--repo did not aim the run at $TGT (rc=$WRC): $(printf '%s' "$WOUT" | tail -2 | tr '\n' ' ')"
fi
# The run must NOT have aimed at the skeleton. Without this, a worker that ignored
# --repo entirely and failed for its own reasons could still satisfy the case above.
grep -q "git fetch failed in $REPO\b" <<<"$WOUT" \
  && bad "the run aimed at the SKELETON despite --repo, so work would land in the wrong repo" \
  || ok "the run did not fall back to the skeleton checkout"
# No real Slack. Assert the stub is what absorbed the page.
if [ -f "$WORK/notify.log" ]; then
  grep -q 'NOTIFY-STUB' "$WORK/notify.log" \
    && ok "the INFRA page went to the stub, not to real Slack" \
    || bad "notify.log exists but carries no stub marker"
else
  ok "no page emitted on this path (and none could reach real Slack: KIPI_NOTIFY is stubbed)"
fi

echo
echo "== 12. control code stays on the SKELETON while work follows the target =="
# $SKEL means two different things and conflating them breaks the agent. Registered
# instances carry a worker copy but NO ./kipi entrypoint and no plugins/prd-os, so a
# --repo that repointed everything would hand the agent "bash <instance>/kipi linear
# progress ..." and "python3 <instance>/plugins/prd-os/..." -- both nonexistent.
# Work (fetch, worktree, auto-merge, project identity) follows the target; tooling
# references stay on the skeleton that is actually running.
grep -qE 'TARGET_REPO' "$WORKER" \
  && ok "the worker has a TARGET_REPO identity distinct from SKEL" \
  || bad "no TARGET_REPO in the worker: work and control code are still the same variable"
grep -qE 'git -C "\$TARGET_REPO" (fetch|worktree|rev-parse)' "$WORKER" \
  && ok "git work (fetch/worktree) follows TARGET_REPO" \
  || bad "git work still runs against SKEL, so an opted-in repo would never be checked out"
grep -qE '\$SKEL/kipi|\$SKEL/plugins' "$WORKER" \
  && ok "control-code references still point at the skeleton" \
  || bad "the agent's kipi/prd-os references were repointed at a repo that has neither"
# NO CWD-RELATIVE CONTROL SCRIPT IN THE AGENT PROMPT (ASK-3526). The agent runs
# with cwd = the target worktree, so `python3 q-system/...` runs the TARGET's
# copy: stale in an instance, absent in a repo with no q-system. That was the one
# place a target copy of control code really executed, and it is what made
# preflight's control-code hash look necessary.
# Matched anywhere on a line, not only at its start, so a backticked or chained
# form (`cd x && python3 q-system/...`) is caught too (review of PR #574).
# Quoted and .claude-relative forms too (PR #574 round 3): a control script
# reached as "q-system/..." or .claude/... runs from the target just the same.
REL_CTRL="$(grep -nE '(python3|bash)[[:space:]]+["'"'"']?(\./)?(q-system/|plugins/|\.claude/|kipi[[:space:]])' "$WORKER")"
[ -z "$REL_CTRL" ] \
  && ok "no agent-prompt command runs a control script relative to the target worktree" \
  || bad "the prompt runs a control script from the target worktree, not the skeleton: $REL_CTRL"
# The registry itself lives in the skeleton; only the path being looked UP is the target.
grep -qE 'REG="\$SKEL/instance-registry.json"' "$WORKER" \
  && ok "identity is resolved from the SKELETON's registry, keyed on the target path" \
  || bad "the registry is read from the target repo, which does not carry one"

echo
echo "== 13. branch protection must carry a REVIEW or CHECK gate (codex finding-2) =="
# The exact shape codex called: protection that exists but only blocks force
# pushes. The endpoint returns 200, so the first version accepted it -- while the
# worker arms auto-merge and lands code with nothing in its way. This fixture
# passes the OLD check and must fail the new one.
WEAK="$WORK/weakprot"; mkdir -p "$WEAK"
cat > "$WEAK/gh" <<'WEAKSTUB'
#!/usr/bin/env bash
case "$1 ${2:-}" in
  "auth status") echo ok; exit 0 ;;
esac
case "${*}" in
  *"/protection"*) echo '{"allow_force_pushes":{"enabled":false},"required_linear_history":{"enabled":true}}'; exit 0 ;;
  "repo view"*)    echo seen; exit 0 ;;
  "api repos/"*)   echo main; exit 0 ;;
esac
exit 0
WEAKSTUB
chmod +x "$WEAK/gh"
WOUT2="$(PATH="$WEAK:$PATH" bash "$PREFLIGHT" "$GOOD" "https://github.com/assafkip/good.git" 2>&1)"
WRC2=$(PATH="$WEAK:$PATH" bash "$PREFLIGHT" "$GOOD" "https://github.com/assafkip/good.git" >/dev/null 2>&1; echo $?)
{ [ "$WRC2" != "0" ] && grep -q 'branch-protection' <<<"$WOUT2"; } \
  && ok "protection with no required review and no required check is REFUSED" \
  || bad "THE DEFECT (finding-2): force-push-only protection passed as a review gate: $WOUT2"
# Control: a branch that DOES require reviews must still pass, or the check has
# just become "always refuse", which is safe and useless.
[ "$(pf_rc "$GOOD")" = "0" ] \
  && ok "protection WITH required reviews still passes (not a blanket refusal)" \
  || bad "the review-gated control was refused, so this check now refuses everything"

echo
echo "== 14. hook parity compares GUARD SCRIPTS, not event names (codex finding-3) =="
# The bypass codex found: keep one hook under every event, drop the blocking
# guards. Event names all still present, so the old check passed.
HK2="$(make_good_repo hookshallow)"
python3 - "$HK2/.claude/settings.json" <<'PY'
import json, sys
p = sys.argv[1]
d = json.load(open(p))
# Keep EVERY event name, with one harmless hook each. This is the shape that
# defeated the event-name comparison.
d["hooks"] = {ev: [{"hooks": [{"command": "true"}]}] for ev in d.get("hooks", {})}
json.dump(d, open(p, "w"), indent=2)
PY
fixture_git "$HK2" commit -qam shallow >/dev/null 2>&1
HOUT="$(run_preflight "$HK2")"
{ [ "$(pf_rc "$HK2")" != "0" ] && grep -q 'hooks' <<<"$HOUT"; } \
  && ok "every event present but the guards stripped is REFUSED" \
  || bad "THE DEFECT (finding-3): guard-stripped hooks passed on event names alone: $HOUT"
grep -q 'guards=' <<<"$HOUT" \
  && ok "the refusal names the missing guard scripts, not just the events" \
  || bad "the refusal does not say which guards are missing: $HOUT"

echo
echo "== 15. the whole selection turn is under one lock (codex finding-4) =="
grep -q '^turn_lock() {' "$DISPATCH" \
  && ok "a turn lock exists" \
  || bad "no turn_lock: read-select-advance is still three unsynchronised steps"
# It must be taken BEFORE the pick list is computed, or it locks nothing that matters.
LOCK_LINE="$(grep -n 'turn_lock' "$DISPATCH" | grep -v '^.*turn_lock() {' | head -1 | cut -d: -f1)"
PICK_LINE="$(grep -n 'PICKS="\$(pick_list)"' "$DISPATCH" | head -1 | cut -d: -f1)"
{ [ -n "$LOCK_LINE" ] && [ -n "$PICK_LINE" ] && [ "$LOCK_LINE" -lt "$PICK_LINE" ]; } \
  && ok "the turn lock is acquired before the pick list is computed" \
  || bad "the lock is taken after selection, so two dispatchers still select together"
# Behavioural: a second acquirer must actually be refused while the first holds it.
TL="$WORK/turnlock.d"
LOCKH="$WORK/lock.sh"
{ echo 'set -uo pipefail'; echo 'say() { :; }'
  awk '/^turn_lock\(\) \{/,/^\}/' "$DISPATCH"
  echo 'turn_lock && echo GOT || echo DENIED'; } > "$LOCKH"
mkdir -p "$(dirname "$TL")"
A="$(KIPI_DISPATCH_TURNLOCK="$TL" bash "$LOCKH" 2>/dev/null)"
# The first shell exited, and its EXIT trap released the lock -- so hold it by
# hand to model a dispatcher that is still mid-turn.
mkdir -p "$TL"
B="$(KIPI_DISPATCH_TURNLOCK="$TL" bash "$LOCKH" 2>/dev/null)"
rmdir "$TL" 2>/dev/null || true
{ [ "$A" = "GOT" ] && [ "$B" = "DENIED" ]; } \
  && ok "a second dispatcher is DENIED while the turn is held ($A then $B)" \
  || bad "the turn lock is not exclusive ($A then $B)"

# THE SAME CASE UNDER uutils mkdir (ASK-3915, the ASK-3968 race). On Ubuntu 26.04
# mkdir is uutils coreutils, which treats EEXIST as success inside its check-then-
# create window. A shim mkdir that says yes to an existing directory is that window
# made permanent, so the case is deterministic on any OS: a held turn (lock dir plus
# its owner marker, which sits BESIDE the dir) must still DENY the second dispatcher.
UUMKDIR="$WORK/uumkdir"; mkdir -p "$UUMKDIR"
printf '#!/bin/sh\n/bin/mkdir "$@" 2>/dev/null\nexit 0\n' > "$UUMKDIR/mkdir"; chmod +x "$UUMKDIR/mkdir"
mkdir -p "$TL"; printf 'pid=1\n' > "$TL.owner"
C="$(PATH="$UUMKDIR:$PATH" KIPI_DISPATCH_TURNLOCK="$TL" bash "$LOCKH" 2>/dev/null)"
[ "$C" = "DENIED" ] \
  && ok "a mkdir that says yes to a held turn still DENIES the second dispatcher" \
  || bad "under a uutils-style mkdir a held turn was taken again ($C): two dispatchers share one turn"
# A stale lock that carries its owner marker is still reaped, or every later turn
# is denied forever.
touch -t 202601010000 "$TL" "$TL.owner"
D="$(KIPI_DISPATCH_TURNLOCK="$TL" bash "$LOCKH" 2>/dev/null)"
[ "$D" = "GOT" ] \
  && ok "a stale turn lock with its owner marker is reaped and taken" \
  || bad "a stale turn lock with an owner marker was never reaped ($D): the dispatcher wedges"
{ [ -e "$TL" ] || [ -e "$TL.owner" ]; } && bad "the turn lock outlived the shell that held it" || ok "the turn lock is released, marker and all"

# A ROLLBACK MUST NOT WEDGE THE FLEET (PR #635 round 1, major). Every copy before
# ASK-3915 reaps with a bare rmdir, which refuses a directory that is not empty,
# and pinned checkouts let an old and a new copy share this path. A holder killed
# mid-turn runs no EXIT trap, so what it leaves is what an old reaper meets: the
# lock directory has to be EMPTY, the marker beside it.
LOCKK="$WORK/lockk.sh"
{ echo 'set -uo pipefail'; echo 'say() { :; }'
  awk '/^turn_lock\(\) \{/,/^\}/' "$DISPATCH"
  echo 'turn_lock && { echo GOT; kill -9 $$; }'; } > "$LOCKK"
K="$(KIPI_DISPATCH_TURNLOCK="$TL" bash "$LOCKK" 2>/dev/null)"
{ [ "$K" = "GOT" ] && [ -d "$TL" ] && [ -z "$(ls -A "$TL")" ] && rmdir "$TL"; } \
  && ok "a holder killed mid-turn leaves an empty lock dir, so an older copy's rmdir can still reap it" \
  || bad "a killed holder left a lock an older reaper cannot clear ($K; contents: $(ls -A "$TL" 2>/dev/null | tr '\n' ' ')): a rollback wedges dispatch"
# What that older reaper leaves behind is a marker with no directory. It ages out,
# or this copy is the one that wedges.
[ -e "$TL.owner" ] || printf 'pid=1\n' > "$TL.owner"
S1="$(KIPI_DISPATCH_TURNLOCK="$TL" bash "$LOCKH" 2>/dev/null)"
touch -t 202601010000 "$TL.owner"; rmdir "$TL" 2>/dev/null || true
S2="$(KIPI_DISPATCH_TURNLOCK="$TL" bash "$LOCKH" 2>/dev/null)"
{ [ "$S1" = "DENIED" ] && [ "$S2" = "GOT" ]; } \
  && ok "a fresh marker alone still holds the turn, and a stale one alone is reaped ($S1 then $S2)" \
  || bad "a marker with no lock dir is misjudged ($S1 then $S2; want DENIED then GOT)"
{ [ -e "$TL" ] || [ -e "$TL.owner" ]; } && bad "the reaped-marker turn was not released" || true

# RELEASED ONLY BY ITS OWNER (PR #635 round 1, minor). A turn can outlive the
# 3600s reap window, because kipi work runs inside it. When a second dispatcher
# reaps that holder and takes the turn, the first one exiting must not delete the
# second one's lock, or a third walks in mid-turn.
LOCKW="$WORK/lockw.sh"
{ echo 'set -uo pipefail'; echo 'say() { :; }'
  awk '/^turn_lock\(\) \{/,/^\}/' "$DISPATCH"
  echo 'if turn_lock; then echo GOT; while [ ! -e "$REL" ]; do sleep 0.1; done; else echo DENIED; fi'; } > "$LOCKW"
wait_got() { local i; for i in $(seq 1 50); do [ "$(cat "$1" 2>/dev/null)" = "GOT" ] && return 0; sleep 0.1; done; return 1; }
TL3="$WORK/turnlock3.d"
REL="$WORK/rel1" KIPI_DISPATCH_TURNLOCK="$TL3" bash "$LOCKW" > "$WORK/p1.out" 2>/dev/null & P1=$!
wait_got "$WORK/p1.out"
touch -t 202601010000 "$TL3" "$TL3.owner"
REL="$WORK/rel2" KIPI_DISPATCH_TURNLOCK="$TL3" bash "$LOCKW" > "$WORK/p2.out" 2>/dev/null & P2=$!
wait_got "$WORK/p2.out"
: > "$WORK/rel1"; wait "$P1" 2>/dev/null
P3="$(KIPI_DISPATCH_TURNLOCK="$TL3" bash "$LOCKH" 2>/dev/null)"
: > "$WORK/rel2"; wait "$P2" 2>/dev/null
{ [ "$(cat "$WORK/p2.out")" = "GOT" ] && [ "$P3" = "DENIED" ]; } \
  && ok "a reaped holder exiting leaves the new holder's lock alone (third dispatcher $P3)" \
  || bad "a reaped holder released a lock it no longer owned (second $(cat "$WORK/p2.out"), third $P3): two dispatchers share a turn"
{ [ -e "$TL3" ] || [ -e "$TL3.owner" ]; } && bad "the new holder's lock outlived it" || ok "the new holder releases its own lock on exit"

# A REAPER THAT LOST THE RACE MUST NOT UNLINK THE WINNER'S MARKER (ASK-3978, PR #635
# round 2). The age is read, then the path is removed. A reaper paused between the
# two (it used to log there) finds the path holding the winner's FRESH marker, and
# unlinking it leaves a lock the winner's owner-only release will not remove: every
# turn DENIED for an hour, nothing alive holding it. Modelled by a reaper whose log
# write sleeps, so the winner reaps and takes the turn inside that window.
LOCKS="$WORK/locks.sh"
{ echo 'set -uo pipefail'; echo 'say() { sleep 2; }'
  awk '/^turn_lock\(\) \{/,/^\}/' "$DISPATCH"
  echo 'turn_lock && echo GOT || echo DENIED'; } > "$LOCKS"
TL4="$WORK/turnlock4.d"
mkdir -p "$TL4"; printf 'pid=1\n' > "$TL4.owner"; touch -t 202601010000 "$TL4" "$TL4.owner"
KIPI_DISPATCH_TURNLOCK="$TL4" bash "$LOCKS" > "$WORK/slow.out" 2>/dev/null & SLOW=$!
sleep 0.5
REL="$WORK/rel4" KIPI_DISPATCH_TURNLOCK="$TL4" bash "$LOCKW" > "$WORK/w4.out" 2>/dev/null & W4=$!
wait_got "$WORK/w4.out"
wait "$SLOW" 2>/dev/null
W4_MARK="$(cat "$TL4.owner" 2>/dev/null)"
: > "$WORK/rel4"; wait "$W4" 2>/dev/null
AFTER="$(KIPI_DISPATCH_TURNLOCK="$TL4" bash "$LOCKH" 2>/dev/null)"
{ [ "$(cat "$WORK/w4.out")" = "GOT" ] && [ -n "$W4_MARK" ] && [ "$W4_MARK" != "pid=1" ] && [ "$AFTER" = "GOT" ]; } \
  && ok "a reaper that lost the race leaves the winner's marker, and the turn frees on the winner's exit" \
  || bad "a slow reaper unlinked the winner's fresh marker (winner $(cat "$WORK/w4.out"), marker '${W4_MARK}', next turn $AFTER): dispatch stalls an hour"
rmdir "$TL4" 2>/dev/null; rm -f "$TL4.owner" 2>/dev/null; true
# The same window opened at the READ, which only the re-check closes: a stat that
# answers with what it saw, but late. The loser's age reading is the stale marker's;
# by the time it acts, the winner has replaced it.
SLOWSTAT="$WORK/slowstat"; mkdir -p "$SLOWSTAT"
REALSTAT="$(command -v stat)"
printf '#!/bin/sh\nout="$(%s "$@")" || exit $?\nsleep 2\nprintf "%%s\\n" "$out"\n' "$REALSTAT" > "$SLOWSTAT/stat"; chmod +x "$SLOWSTAT/stat"
mkdir -p "$TL4"; printf 'pid=1\n' > "$TL4.owner"; touch -t 202601010000 "$TL4" "$TL4.owner"
PATH="$SLOWSTAT:$PATH" KIPI_DISPATCH_TURNLOCK="$TL4" bash "$LOCKH" > "$WORK/slow2.out" 2>/dev/null & SLOW=$!
sleep 0.5
REL="$WORK/rel5" KIPI_DISPATCH_TURNLOCK="$TL4" bash "$LOCKW" > "$WORK/w5.out" 2>/dev/null & W5=$!
wait_got "$WORK/w5.out"
wait "$SLOW" 2>/dev/null
W5_MARK="$(cat "$TL4.owner" 2>/dev/null)"
: > "$WORK/rel5"; wait "$W5" 2>/dev/null
AFTER2="$(KIPI_DISPATCH_TURNLOCK="$TL4" bash "$LOCKH" 2>/dev/null)"
{ [ "$(cat "$WORK/w5.out")" = "GOT" ] && [ -n "$W5_MARK" ] && [ "$W5_MARK" != "pid=1" ] && [ "$AFTER2" = "GOT" ]; } \
  && ok "a reaper whose age reading went stale re-checks, and leaves the winner's marker" \
  || bad "a reaper acted on a stale age reading and unlinked the winner's marker (winner $(cat "$WORK/w5.out"), marker '${W5_MARK}', next turn $AFTER2)"
rmdir "$TL4" 2>/dev/null; rm -f "$TL4.owner" 2>/dev/null; true
# A REAP THAT FAILED SAYS SO (PR #639 round 1). A stale lock dir that is not empty
# refuses rmdir; the log must not report a clean reap while every turn is denied.
LOCKV="$WORK/lockv.sh"
{ echo 'set -uo pipefail'; echo 'say() { echo "SAY: $*"; }'
  awk '/^turn_lock\(\) \{/,/^\}/' "$DISPATCH"
  echo 'turn_lock && echo GOT || echo DENIED'; } > "$LOCKV"
mkdir -p "$TL4"; : > "$TL4/stray"; touch -t 202601010000 "$TL4"
V="$(KIPI_DISPATCH_TURNLOCK="$TL4" bash "$LOCKV" 2>/dev/null)"
case "$V" in
  *"could NOT be removed"*DENIED) ok "a stale lock that cannot be removed is logged as such, and the turn is denied" ;;
  *) bad "a failed reap was not reported as failed: $(printf '%s' "$V" | tr '\n' ' ')" ;;
esac
grep -q 'reaped a stale' <<<"$V" && bad "a failed reap was still logged as a clean reap" || true
rm -f "$TL4/stray" "$TL4.owner" 2>/dev/null; rmdir "$TL4" 2>/dev/null; true

# THE SAME CASE UNDER GNU stat. This is the CI failure, reproduced on purpose.
# The BSD form `stat -f %m` is valid on macOS and means --file-system on GNU,
# where %m is read as a FILE operand: stat errors on it, still prints a block for
# the real path, and exits 1 -- so the || fallback ALSO runs and its output is
# appended. mtime became multi-line junk, the arithmetic died with
# "File: unbound variable", and `set -u` makes that FATAL, so turn_lock killed
# its caller instead of returning 1. Output was empty, which the assertion above
# reported as "(GOT then )" -- a crash wearing the costume of a lock failure.
#
# Without this fixture the suite is green on a mac and red in CI forever.
GNUSTAT="$WORK/gnustat"; mkdir -p "$GNUSTAT"
cat > "$GNUSTAT/stat" <<'GNUSTUB'
#!/usr/bin/env bash
if [ "$1" = "-f" ]; then
  shift; rc=0
  for op in "$@"; do
    if [ "$op" = "%m" ]; then echo "stat: cannot read file system information for '%m'" >&2; rc=1
    else printf '  File: "%s"
    ID: 1234abcd Namelen: 255 Type: ext4
' "$op"; fi
  done
  exit $rc
fi
if [ "$1" = "-c" ]; then shift; fmt="$1"; shift
  # Deliberate: this heredoc BUILDS a fake GNU stat (it answers -c %Y), and the
  # BSD -f %m below is the real macOS stat it delegates to in order to fake that
  # GNU answer. Making the line "portable" would break the stub it constructs.
  # The marker must sit on the hit line itself (portability-lint.sh:54 matches
  # the matched line, not the one above it).
  [ "$fmt" = "%Y" ] && { command stat -f %m "$1" 2>/dev/null || echo 1; exit 0; } # portability-lint-skip
fi
exit 1
GNUSTUB
chmod +x "$GNUSTAT/stat"
TL2="$WORK/turnlock2.d"
G1="$(PATH="$GNUSTAT:$PATH" KIPI_DISPATCH_TURNLOCK="$TL2" bash "$LOCKH" 2>/dev/null)"
mkdir -p "$TL2"
G2="$(PATH="$GNUSTAT:$PATH" KIPI_DISPATCH_TURNLOCK="$TL2" bash "$LOCKH" 2>/dev/null)"
rmdir "$TL2" 2>/dev/null || true
[ -n "$G2" ] \
  && ok "under GNU stat the second acquirer still RETURNS (no fatal set -u crash)" \
  || bad "THE CI DEFECT: turn_lock produced NO output under GNU stat -- it killed its caller"
{ [ "$G1" = "GOT" ] && [ "$G2" = "DENIED" ]; } \
  && ok "the turn lock is exclusive under GNU stat too ($G1 then $G2)" \
  || bad "turn lock wrong under GNU stat ($G1 then $G2)"

echo
echo "== 16. null review protection is NOT a review gate (codex r2) =="
# GitHub returns required_pull_request_reviews with a value of NULL when review
# requirements are disabled. A presence test reads that as "reviews required".
NULLP="$WORK/nullprot"; mkdir -p "$NULLP"
cat > "$NULLP/gh" <<'NULLSTUB'
#!/usr/bin/env bash
case "$1 ${2:-}" in
  "auth status") echo ok; exit 0 ;;
esac
case "${*}" in
  *"/protection"*) echo '{"required_pull_request_reviews":null,"required_status_checks":null}'; exit 0 ;;
  "repo view"*)    echo seen; exit 0 ;;
  "api repos/"*)   echo main; exit 0 ;;
esac
exit 0
NULLSTUB
chmod +x "$NULLP/gh"
NOUT="$(PATH="$NULLP:$PATH" bash "$PREFLIGHT" "$GOOD" "https://github.com/assafkip/good.git" 2>&1)"
NRC=$(PATH="$NULLP:$PATH" bash "$PREFLIGHT" "$GOOD" "https://github.com/assafkip/good.git" >/dev/null 2>&1; echo $?)
{ [ "$NRC" != "0" ] && grep -q 'branch-protection' <<<"$NOUT"; } \
  && ok "required_pull_request_reviews:null is REFUSED, not read as a gate" \
  || bad "THE DEFECT: null review protection accepted as a review gate: $NOUT"

echo
echo "== 17. named guard scripts must EXIST in the target (codex r2 / adversarial) =="
# The green fixture copies settings.json and none of the hook files, which is
# exactly the shape that passed a basename comparison. Give one repo the real
# guard files and prove the difference is what decides it.
NOGUARD="$(make_good_repo noguard noguards)"
GOUT="$(run_preflight "$NOGUARD")"
{ [ "$(pf_rc "$NOGUARD")" != "0" ] && grep -q 'hooks' <<<"$GOUT"; } \
  && ok "a repo naming guards it does not actually have is REFUSED" \
  || bad "THE DEFECT: guard scripts named but absent still passed: $GOUT"
grep -q 'absent=' <<<"$GOUT" \
  && ok "the refusal names the guard files that are missing from disk" \
  || bad "the refusal does not distinguish absent files from unwired ones: $GOUT"

echo
echo "== 18. a non-home repo IS entered, and only downstream of preflight (ASK-738) =="
# THIS CASE WAS INVERTED BY ASK-738, DELIBERATELY. It used to assert the presence of
# the sp-9421b9b7 HOLD ("cross-repo gh scoping is unfinished"), which refused every
# non-home repo unconditionally. That hold existed because `gh` binds to the process
# cwd and ignored the target repo, so three call sites acted on kipi-system while
# `git -C` worked in the target. That is fixed, so the hold is gone -- and a test
# still asserting it would pin the defect the issue was chartered to remove.
#
# What replaces it is not "nothing". Entry is now gated by pick_list running the REAL
# preflight (every check in this file) before any repo reaches the worker, and the
# behavioural proof that a client repo is still refused with the hold gone lives in
# test-dispatch-client-refusal-after-hold.sh, which drives the dispatcher for real and
# asserts on argv. This case holds the SOURCE-SHAPE half: the wiring exists, and
# nothing reaches the worker ahead of the gate.
grep -q 'HOLD \$TARGET_NAME' "$DISPATCH" \
  && bad "the sp-9421b9b7 HOLD is still in kipi-dispatch.sh; ASK-738 removed it" \
  || ok "the sp-9421b9b7 blanket hold is gone"

# THE HOLD WAS ALSO CARRYING WIRING THAT WAS NEVER POPULATED. WORK_ARGS was declared
# empty and the hold exited above it, so deleting the hold alone would have dispatched
# the TARGET's turn against the HOME repo -- consuming a client's rotation slot to run
# kipi-system's queue. Both carriers are required: --repo is what the worker parses,
# KIPI_TARGET_REPO is what crosses converge.sh (which forwards only its own args).
grep -q 'WORK_ARGS="--repo' "$DISPATCH" \
  && ok "cross-repo entry passes --repo to the worker" \
  || bad "the hold is gone but WORK_ARGS is never populated, so a target's turn would run the HOME repo's queue"
grep -q 'export KIPI_TARGET_REPO=' "$DISPATCH" \
  && ok "cross-repo entry exports KIPI_TARGET_REPO for converge" \
  || bad "KIPI_TARGET_REPO is not exported, so the worker targets the repo and converge does not"

# ORDER IS THE SAFETY PROPERTY, and it is the one thing the old case got right.
PFLINE="$(grep -n 'bash "\$PREFLIGHT"' "$DISPATCH" | head -1 | cut -d: -f1)"
WORKLINE="$(grep -n 'bash ./kipi work' "$DISPATCH" | head -1 | cut -d: -f1)"
{ [ -n "$PFLINE" ] && [ -n "$WORKLINE" ] && [ "$PFLINE" -lt "$WORKLINE" ]; } \
  && ok "the preflight is reached BEFORE any worker is invoked" \
  || bad "the preflight does not precede the worker call, so an agent could start in an unvetted repo"

echo "== 19. a CLIENT ENGAGEMENT repo is ENTERED like any repo (RULE-2026-10-30-A) =="
# Founder, 2026-10-30, verbatim: "If consulting tickets and client project tickets
# are not in the worker, they will never get done. I want to change the ruling that
# they stay out. The unattended agent should and can reach client repos to work on
# the tickets. That's the ruling from now on." It supersedes the 2026-08-13
# decision ("no. unattended agents should not reach a client repo") that this case
# used to assert, with the opposite expectation.
#
# EVERY NAME HERE IS INVENTED. This repo is public and client-name-guard.py blocks
# client names reaching it. The property is about PATH SHAPE: a repo under an
# engagement root, and the root itself, get no refusal for being there.

# make_good_repo builds at $WORK/$name and pins origin to that same name, so it
# cannot build a NESTED path whose registry row name differs.
make_good_repo_at() {
  local rowname="$1"
  local sub="$2"
  local dir
  dir="$(make_good_repo "$sub")"
  fixture_git "$dir" remote set-url origin "https://github.com/assafkip/$rowname.git" >/dev/null 2>&1
  printf '%s' "$dir"
}

NEWCLIENT="$(make_good_repo_at newclient consulting/projects/zzz-new-client)"
INTELCLIENT="$(make_good_repo_at intelclient intel/projects/zzz-other-client)"
ROOTREPO="$(make_good_repo_at rootrepo consulting)"
OWNPROJ="$(make_good_repo_at ownproj cole-gtm/projects/own-thing)"

for CASE in "newclient:$NEWCLIENT" "intelclient:$INTELCLIENT" "rootrepo:$ROOTREPO"; do
  _n="${CASE%%:*}"; _p="${CASE#*:}"
  OUT="$(run_preflight "$_p" "https://github.com/assafkip/$_n.git")"
  { [ "$(pf_rc "$_p" "https://github.com/assafkip/$_n.git")" = "0" ] \
      && ! grep -q 'client-repo' <<<"$OUT"; } \
    && ok "client-shaped repo $_n passes preflight with no client-repo refusal" \
    || bad "client-shaped repo $_n is still refused, against RULE-2026-10-30-A: $OUT"
done

# THE REMAINING CHECKS STILL PROTECT CLIENT WORK. The reversal removed one refusal,
# not the gate: a client repo with the kill switch dropped, or with a human's
# uncommitted work in it, must still refuse. Without this the section would pass
# on a preflight that waves every client repo through.
CLIENTKS="$(make_good_repo_at clientks consulting/projects/zzz-ks-client)"
: > "$CLIENTKS/.kipi-no-dispatch"
OUT="$(run_preflight "$CLIENTKS" "https://github.com/assafkip/clientks.git")"
{ [ "$(pf_rc "$CLIENTKS" "https://github.com/assafkip/clientks.git")" != "0" ] \
    && grep -q '^FAIL kill-switch:' <<<"$OUT"; } \
  && ok "a client repo with .kipi-no-dispatch still refuses, by name" \
  || bad "the kill switch no longer protects a client repo: $OUT"
# The fixture path must not contain the word the assertion greps for, or the
# check passes on the path. The first cut named this dir zzz-dirty-client.
CLIENTDIRTY="$(make_good_repo_at clientwip consulting/projects/zzz-wip-client)"
echo "human work in progress" > "$CLIENTDIRTY/wip.txt"
OUT="$(run_preflight "$CLIENTDIRTY" "https://github.com/assafkip/clientwip.git")"
{ [ "$(pf_rc "$CLIENTDIRTY" "https://github.com/assafkip/clientwip.git")" = "0" ] \
    && [ -f "$CLIENTDIRTY/wip.txt" ]; } \
  && ok "a client repo with uncommitted human work is entered, and the work is untouched" \
  || bad "a client repo with uncommitted work is still refused (check 5 retired, ASK-3526): $OUT"

echo
echo "== 20. an opted-in client repo REACHES the pick list (RULE-2026-10-30-A) =="
# End to end through the dispatcher's own selection, not the preflight alone.
REG5="$WORK/reg5.json"
mk_registry "$REG5" "newclient|$NEWCLIENT|true" "ownproj|$OWNPROJ|true"
# stdout is the SELECTION; stderr carries say().
PICKS5="$(KIPI_DISPATCH_REGISTRY="$REG5" KIPI_DISPATCH_CURSOR="$WORK/cursor5" bash "$HARNESS" 2>"$WORK/say5.log")"
grep -q 'ownproj' <<<"$PICKS5" \
  && ok "the opted-in non-client repo IS selected" \
  || bad "the non-client control never reached the pick list, so this section proves nothing"
grep -q 'newclient' <<<"$PICKS5" \
  && ok "the opted-in client engagement repo IS selected" \
  || bad "an opted-in client repo is still kept out of the pick list: $(cat "$WORK/say5.log")"
grep -q 'REFUSED as client engagement repos' "$WORK/say5.log" \
  && bad "the dispatcher still emits the retired client-refusal count: $(cat "$WORK/say5.log")" \
  || ok "no client-refusal count is emitted"

echo
echo "== 22. an API REFUSAL and a TOOTHLESS branch are different refusals (ASK-755) =="
# The two used to print the same sentence. Both still refuse -- that part was
# never wrong -- but "requires NO review and NO status check" names a GitHub
# setting somebody can go and change, and saying it about a 403 sent a whole
# founder-directed run hunting a toggle that does not exist on a private repo on
# a personal plan. The pair is asserted TOGETHER on purpose: a fix that made the
# 403 honest by making every protection failure vague would pass a test that only
# looked at the 403.
BP="$(make_good_repo bprot)"

OUT_ERR="$(STUB_GH_PROTECTION=apierror run_preflight "$BP")"
case "$OUT_ERR" in
  *"GitHub refused the protection query"*"Upgrade to GitHub Pro"*)
    ok "403: the refusal quotes GitHub own words" ;;
  *) bad "403 was not reported as an API refusal: $OUT_ERR" ;;
esac
case "$OUT_ERR" in
  *"requires NO review and NO status check"*)
    bad "403 still claims the branch is protected-but-toothless, the false sentence" ;;
  *) ok "403: the false protected-but-toothless sentence is gone" ;;
esac
[ "$(STUB_GH_PROTECTION=apierror pf_rc "$BP")" != "0" ] \
  && ok "403: still REFUSES (fail closed is unchanged)" \
  || bad "403 was allowed through -- the fix turned a gate into a filter"

OUT_TOOTH="$(STUB_GH_PROTECTION=toothless run_preflight "$BP")"
case "$OUT_TOOTH" in
  *"requires NO review and NO status check"*)
    ok "toothless: still named as protected-but-toothless" ;;
  *) bad "the real toothless case lost its specific reason: $OUT_TOOTH" ;;
esac
[ "$(STUB_GH_PROTECTION=toothless pf_rc "$BP")" != "0" ] \
  && ok "toothless: still REFUSES" \
  || bad "a branch with no required review and no required check was allowed through"

# The positive control. Without it, a change that refused EVERYTHING would pass
# every assertion above (the or-across-signals shape).
[ "$(STUB_GH_PROTECTION=ok pf_rc "$BP")" = "0" ] \
  && ok "control: a genuinely gated branch still PASSES" \
  || bad "a genuinely gated branch is now refused -- $(run_preflight "$BP")"

echo
echo "== 23. the PRIVATE overlay opts a repo in without its remote in the public registry (ASK-3526) =="
# Client repos are dispatchable under RULE-2026-10-30-A, but their pinned remotes
# carry client names and client-name-guard.py keeps those out of this public repo.
# The overlay (KIPI_DISPATCH_TARGETS) holds the rows instead. Four readers must
# agree on it: fleet_candidates, slug_for_repo, registry_facts, and the absence
# rule (unset reads nothing, so every other case in this file stays hermetic).
OVR="$(make_good_repo ovrrepo)"
OFFR="$(make_good_repo ovroff)"
REG23="$WORK/reg23.json"
# Both rows are in the public registry WITHOUT an opt-in, like the client rows;
# ovroff carries an explicit recorded OFF.
mk_registry "$REG23" "ovrrepo|$OVR|absent" "ovroff|$OFFR|false"
OVL="$WORK/overlay23.json"
python3 - "$OVL" "$OVR" "$OFFR" <<'PY'
import json, sys
out, ovr, offr = sys.argv[1:4]
json.dump({"instances": [
    {"name": "ovrrepo", "path": ovr,
     "dispatch": {"enabled": True, "expected_remote": "https://github.com/assafkip/ovrrepo.git"}},
    # A TRAILING SLASH, deliberately: the first cut compared path strings, so
    # another spelling of the same directory undid a recorded OFF (PR #577 review).
    {"name": "ovroff", "path": offr + "/",
     "dispatch": {"enabled": True, "expected_remote": "https://github.com/assafkip/ovroff.git"}},
]}, open(out, "w"))
PY
P23="$(KIPI_DISPATCH_REGISTRY="$REG23" KIPI_DISPATCH_TARGETS="$OVL" KIPI_DISPATCH_CURSOR="$WORK/cursor23" bash "$HARNESS" 2>"$WORK/say23.log")"
grep -q 'ovrrepo' <<<"$P23" \
  && ok "an overlay opt-in reaches the pick list" \
  || bad "the overlay row never reached the pick list: $P23 / $(cat "$WORK/say23.log")"
grep -q 'ovroff' <<<"$P23" \
  && bad "the overlay switched on a repo the public registry records as explicitly OFF" \
  || ok "an explicit OFF in the public registry is not overridden by the overlay"
# THE DEFAULT IS WHAT KEEPS EVERY OTHER TEST HERMETIC, so it is driven, not read.
# A fixture HOME holds a planted overlay; with the registry overridden it must not
# be named, with the registry not overridden it must be, and an explicit value wins.
DTD="$WORK/dtd.sh"
{ awk '/^dispatch_targets_default\(\) \{/,/^\}/' "$DISPATCH"; echo 'dispatch_targets_default'; } > "$DTD"
mkdir -p "$WORK/home23/.config/kipi"; : > "$WORK/home23/.config/kipi/dispatch-targets.json"
D1="$(env -u KIPI_DISPATCH_TARGETS HOME="$WORK/home23" KIPI_DISPATCH_REGISTRY="$REG23" bash "$DTD")"
D2="$(env -u KIPI_DISPATCH_TARGETS -u KIPI_DISPATCH_REGISTRY HOME="$WORK/home23" bash "$DTD")"
D3="$(HOME="$WORK/home23" KIPI_DISPATCH_TARGETS="$OVL" KIPI_DISPATCH_REGISTRY="$REG23" bash "$DTD")"
[ -z "$D1" ] \
  && ok "with the registry overridden (a test), the live overlay is not read" \
  || bad "a fixture-driven run names the founder's overlay ($D1), so tests are not hermetic"
[ "$D2" = "$WORK/home23/.config/kipi/dispatch-targets.json" ] \
  && ok "in production (registry not overridden) the overlay defaults under HOME" \
  || bad "the production default is wrong (got '$D2')"
[ "$D3" = "$OVL" ] \
  && ok "an explicit KIPI_DISPATCH_TARGETS wins" \
  || bad "an explicit overlay path was ignored (got '$D3')"
P23B="$(KIPI_DISPATCH_REGISTRY="$REG23" KIPI_DISPATCH_CURSOR="$WORK/cursor23b" bash "$HARNESS" 2>/dev/null)"
grep -q 'ovrrepo' <<<"$P23B" \
  && bad "with no overlay set, the repo was still selected, so the overlay is not what opted it in" \
  || ok "with KIPI_DISPATCH_TARGETS unset, no overlay row is read"
# slug_for_repo takes the overlay PIN over the repo's own origin.
fixture_git "$OVR" remote set-url origin "https://github.com/assafkip/not-the-pin.git" >/dev/null 2>&1
SLUG23="$(KIPI_DISPATCH_TARGETS="$OVL" bash -c '. "$1"; slug_for_repo "$2" "$3"' _ \
  "$REPO/q-system/.q-system/scripts/repo-slug-lib.sh" "$OVR" "$REG23")"
[ "$SLUG23" = "assafkip/ovrrepo" ] \
  && ok "slug_for_repo answers from the overlay pin, not the repo's origin" \
  || bad "slug_for_repo ignored the overlay pin (got '$SLUG23')"
# registry_facts carries the overlay remote, so the worker preflights with the pin.
RF23="$(OVL="$OVL" REG="$REG23" MOD="$REPO/q-system/.q-system/scripts" python3 - <<'PY'
import json, os, sys
sys.path.insert(0, os.environ["MOD"])
import linear_registry
f = linear_registry.registry_facts(os.environ["REG"], None, os.environ["OVL"])
print(json.dumps({r["project"]: r["remote"] for r in f["local_repos"]}))
PY
)"
grep -q '"ovrrepo": "https://github.com/assafkip/ovrrepo.git"' <<<"$RF23" \
  && ok "registry_facts carries the overlay pin for the worker's preflight" \
  || bad "registry_facts dropped the overlay pin: $RF23"

echo
echo "== 24. a target with NO project settings passes check 3 only through the skeleton-supplied set (ASK-3529) =="
# The worker supplies the skeleton's guard set with `claude -p --settings` when
# the issue tree has no .claude/settings.json, so check 3 must judge THAT set
# for such a target, not demand a file the target never carries. Measured
# 2026-10-31: --settings ADDS to project settings, so the set is supplied only
# when there are none; a target WITH settings keeps the parity branch (2c, 14, 17).
NOSET="$(make_good_repo noset)"
fixture_git "$NOSET" rm -q .claude/settings.json >/dev/null 2>&1
fixture_git "$NOSET" commit -qm nosettings >/dev/null 2>&1
OUT="$(run_preflight "$NOSET")"
{ [ "$(pf_rc "$NOSET")" = "0" ] && grep -q '^NOTE hooks:' <<<"$OUT" && ! grep -q '^FAIL hooks' <<<"$OUT"; } \
  && ok "no .claude/settings.json: accepted through the skeleton-supplied guard set, and says so" \
  || bad "a target without project settings is still refused on hooks: $OUT"
OUT="$(run_preflight "$GOOD")"
grep -q '^NOTE hooks:' <<<"$OUT" \
  && bad "a target WITH project settings took the supplied-set branch; it would double-fire every guard: $OUT" \
  || ok "a target with project settings is still judged by parity, never by the supplied set"

# The negative self-test runs against a COPY of the skeleton, because the
# preflight derives its skeleton from its own location and no knob may aim it
# elsewhere. Same layout, every guard copied, then exactly one removed.
FAKESK="$WORK/fakeskel24"
mkdir -p "$FAKESK/q-system/.q-system/scripts"
cp "$PREFLIGHT" "$REPO/q-system/.q-system/scripts/skeleton-guard-settings.py" "$FAKESK/q-system/.q-system/scripts/"
cp "$SKEL_SETTINGS" "$FAKESK/settings-template.json"
copy_guards "$FAKESK"
FAKEPF="$FAKESK/q-system/.q-system/scripts/repo-preflight.sh"
OUT="$(bash "$FAKEPF" "$NOSET" "https://github.com/assafkip/noset.git" 2>&1)"
[ $? = 0 ] \
  && ok "control: the intact skeleton copy accepts the no-settings target (so the refusal below means something)" \
  || bad "control: the intact skeleton copy refused, so the refusal below is unproven: $OUT"
rm -f "$FAKESK/q-system/.q-system/scripts/merge-bypass-gate.py"
OUT="$(bash "$FAKEPF" "$NOSET" "https://github.com/assafkip/noset.git" 2>&1)"; RC=$?
{ [ "$RC" != "0" ] && grep -q '^FAIL hooks:.*merge-bypass-gate.py' <<<"$OUT"; } \
  && ok "the supplied set does not resolve (a guard is missing from the skeleton): refused, naming the guard" \
  || bad "an unresolvable supplied set did not refuse, or did not name the guard (rc=$RC): $OUT"
rm -f "$FAKESK/q-system/.q-system/scripts/skeleton-guard-settings.py"
OUT="$(bash "$FAKEPF" "$NOSET" "https://github.com/assafkip/noset.git" 2>&1)"; RC=$?
{ [ "$RC" != "0" ] && grep -q '^FAIL hooks:' <<<"$OUT"; } \
  && ok "no generator in the skeleton: refused (fail closed), never waved through" \
  || bad "a skeleton with no generator let a no-settings target through (rc=$RC): $OUT"

echo
echo "== 25. a target WITH settings is judged on its own hooks plus the worker overlay (ASK-5212) =="
# linear-worker.sh hands a tree with settings the guard hooks it lacks (ASK-3957,
# skeleton-guard-settings.py --for-tree). Check 3 kept demanding every guard in
# the tree itself, so a non-instance repo with a small settings file of its own
# was refused every tick on guards its agent was given. Shape modelled on that
# repo: no q-system/.q-system/, one hook command, no guard files.
NONINST="$(make_good_repo noninst noguards)"
fixture_git "$NONINST" rm -rq q-system >/dev/null 2>&1
printf '%s\n' '{"hooks":{"PreToolUse":[{"matcher":".*","hooks":[{"type":"command","command":"true"}]}]}}' \
  > "$NONINST/.claude/settings.json"
fixture_git "$NONINST" add -A >/dev/null 2>&1
fixture_git "$NONINST" commit -qm small-settings >/dev/null 2>&1
OUT="$(run_preflight "$NONINST")"
{ [ "$(pf_rc "$NONINST")" = "0" ] && ! grep -q '^FAIL hooks' <<<"$OUT"; } \
  && ok "non-instance tree with its own settings: accepted through the overlay the worker supplies" \
  || bad "a non-instance tree is refused on guards the worker overlay supplies: $OUT"

# The exemption for hooks no overlay can carry is scoped to a tree WITHOUT the
# instance layout. An instance that drops one still refuses, by name.
INSTX="$(make_good_repo instexcl)"
python3 - "$INSTX/.claude/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
for ev, groups in d.get("hooks", {}).items():
    for g in groups:
        g["hooks"] = [h for h in g.get("hooks", []) if "stop-logger.sh" not in (h.get("command") or "")]
json.dump(d, open(p, "w"))
PY
fixture_git "$INSTX" commit -qam drop-stop-logger >/dev/null 2>&1
OUT="$(run_preflight "$INSTX")"
{ [ "$(pf_rc "$INSTX")" != "0" ] && grep -q '^FAIL hooks:.*stop-logger.sh' <<<"$OUT"; } \
  && ok "an instance that drops a guard no overlay can carry still refuses, naming it" \
  || bad "the non-instance exemption leaked to an instance tree: $OUT"

# FAIL CLOSED: a skeleton copy with no renderer cannot supply or exempt anything,
# so the same non-instance tree falls back to strict parity and refuses. Control
# first, on the intact copy, so the refusal is caused by the missing renderer.
FAKESK25="$WORK/fakeskel25"
mkdir -p "$FAKESK25/q-system/.q-system/scripts"
cp "$PREFLIGHT" "$REPO/q-system/.q-system/scripts/skeleton-guard-settings.py" "$FAKESK25/q-system/.q-system/scripts/"
cp "$SKEL_SETTINGS" "$FAKESK25/settings-template.json"
copy_guards "$FAKESK25"
FAKEPF25="$FAKESK25/q-system/.q-system/scripts/repo-preflight.sh"
OUT="$(bash "$FAKEPF25" "$NONINST" "https://github.com/assafkip/noninst.git" 2>&1)"
[ $? = 0 ] \
  && ok "control: the intact skeleton copy accepts the non-instance tree" \
  || bad "control: the intact skeleton copy refused the non-instance tree: $OUT"
rm -f "$FAKESK25/q-system/.q-system/scripts/skeleton-guard-settings.py"
OUT="$(bash "$FAKEPF25" "$NONINST" "https://github.com/assafkip/noninst.git" 2>&1)"; RC=$?
{ [ "$RC" != "0" ] && grep -q '^FAIL hooks:' <<<"$OUT"; } \
  && ok "no renderer: the non-instance tree is refused on strict parity (fail closed)" \
  || bad "no renderer let a non-instance tree through (rc=$RC): $OUT"

echo
echo "== 26. a hook-parity gap is refused, naming the job that clears it; preflight runs no updater (ASK-7759) =="
# PR #1367 ran kipi-update.sh --only <name> from here. Live it never repaired:
# dispatch runs preflight from a DETACHED-HEAD worktree with an origin remote,
# the updater aborts there, and each attempt cost ~70 s in the pick loop. Had it
# run, it would have committed in the instance's MAIN checkout. So this case is
# built in the shape dispatch really runs in, not a plain scratch copy:
#   - the skeleton is a git repo with an origin remote, and preflight runs from
#     a `git worktree add --detach` of it (the pinned dispatch checkout's shape);
#   - the instance is a git repo with an uncommitted human file.
# A stub kipi-update.sh sits where the skeleton's updater lives, as a tripwire:
# any call is the defect. The registry is a fixture inside the skeleton copy.
SK26SRC="$WORK/skel26src"
mkdir -p "$SK26SRC/q-system/.q-system/scripts"
cp "$PREFLIGHT" "$REPO/q-system/.q-system/scripts/skeleton-guard-settings.py" \
   "$REPO/q-system/.q-system/scripts/com.kipi.lessons-daily.plist" "$SK26SRC/q-system/.q-system/scripts/"
cp "$SKEL_SETTINGS" "$SK26SRC/settings-template.json"
copy_guards "$SK26SRC"
cat > "$SK26SRC/kipi-update.sh" <<STUB
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$WORK/upd26.calls"
exit 0
STUB
DRIFT="$(make_good_repo drift26)"
drop_stop_logger() {
  python3 - "$1/.claude/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
for ev, groups in d.get("hooks", {}).items():
    for g in groups:
        g["hooks"] = [h for h in g.get("hooks", []) if "stop-logger.sh" not in (h.get("command") or "")]
json.dump(d, open(p, "w"))
PY
}
drop_stop_logger "$DRIFT"
UNREG="$(make_good_repo unreg26)"; drop_stop_logger "$UNREG"
printf '{"instances":[{"name":"drift26","path":"%s"}]}\n' "$DRIFT" > "$SK26SRC/instance-registry.json"
git -C "$SK26SRC" init -q -b main
git -C "$SK26SRC" add -A
git -C "$SK26SRC" -c user.email=t@t -c user.name=t commit -q -m skel26
git init -q --bare "$WORK/skel26.git"
git -C "$SK26SRC" remote add origin "$WORK/skel26.git"
git -C "$SK26SRC" push -q origin main
git -C "$SK26SRC" worktree add -q --detach "$WORK/skel26pin" main
FAKEPF26="$WORK/skel26pin/q-system/.q-system/scripts/repo-preflight.sh"
COMMON26="$(git -C "$WORK/skel26pin" rev-parse --path-format=absolute --git-common-dir)"
# The human's uncommitted file in the instance's main checkout.
echo "half-written note" > "$DRIFT/human-notes.md"
calls26() { [ -f "$WORK/upd26.calls" ] && wc -l < "$WORK/upd26.calls" | tr -d ' ' || echo 0; }
pf26() { bash "$FAKEPF26" "$1" "https://github.com/assafkip/$(basename "$1").git" 2>&1; }

{ [ -z "$(git -C "$WORK/skel26pin" symbolic-ref -q HEAD)" ] \
    && [ -n "$(git -C "$WORK/skel26pin" remote get-url origin)" ]; } \
  && ok "control: preflight runs from a detached-HEAD worktree with an origin remote" \
  || bad "control: the skeleton fixture is not the pinned dispatch checkout's shape"

ST0="$(git -C "$DRIFT" status --porcelain; git -C "$DRIFT" rev-parse HEAD)"
: > "$WORK/upd26.calls"
OUT="$(KIPI_PREFLIGHT_CLOCK=2026-12-21T09:30:00 pf26 "$DRIFT")"; RC=$?
ST1="$(git -C "$DRIFT" status --porcelain; git -C "$DRIFT" rev-parse HEAD)"
{ [ "$RC" != "0" ] && [ "$(calls26)" = "0" ] \
    && grep -q '^FAIL hooks:.*stop-logger.sh.*cleared by lessons-daily.sh (com.kipi.lessons-daily).*drift26, next run 2026-12-22 08:00 local; to run it now, kickstart gui/[0-9]*/com.kipi.lessons-daily' <<<"$OUT"; } \
  && ok "drifted hooks: refused, the updater is never run, the line names lessons-daily and its next run" \
  || bad "a parity gap ran the updater or the FAIL line does not name the clearing job and time (rc=$RC calls=$(calls26)): $OUT"
{ [ "$ST0" = "$ST1" ] && [ ! -e "$COMMON26/kipi-update.skeleton.run" ]; } \
  && ok "the instance's main checkout is untouched (human file uncommitted, same HEAD), no skeleton marker" \
  || bad "the refusal changed the instance's main checkout or left a skeleton marker: before=[$ST0] after=[$ST1]"

# Before 08:00 the next run is the same day: the time is computed, not a constant.
OUT="$(KIPI_PREFLIGHT_CLOCK=2026-12-21T07:59:00 pf26 "$DRIFT")"
grep -q 'next run 2026-12-21 08:00 local' <<<"$OUT" \
  && ok "before the run time, the next run is today" \
  || bad "the next run is not today at 07:59: $OUT"

# The time is read from the tracked plist template, not written into preflight
# (ASK-7759 wave 4: the wave 3 verifier hard-coded 8,0 and all 108 checks stayed
# green). Move the template's run time and the line must follow it.
python3 - "$WORK/skel26pin/q-system/.q-system/scripts/com.kipi.lessons-daily.plist" <<'PY'
import plistlib, sys
p = sys.argv[1]; d = plistlib.load(open(p, "rb"))
d["StartCalendarInterval"] = {"Hour": 6, "Minute": 15}
plistlib.dump(d, open(p, "wb"))
PY
OUT="$(KIPI_PREFLIGHT_CLOCK=2026-12-21T09:30:00 pf26 "$DRIFT")"
grep -q 'next run 2026-12-22 06:15 local' <<<"$OUT" \
  && ok "the next run time is the plist template's (06:15 after a template edit), not a constant" \
  || bad "the next run did not follow the plist template's 06:15: $OUT"

# A repo with no registry row is not in the fan-out: the line says nothing picks it up.
OUT="$(pf26 "$UNREG")"; RC=$?
{ [ "$RC" != "0" ] && [ "$(calls26)" = "0" ] && grep -q '^FAIL hooks:.*nothing picks this up: no row in instance-registry.json' <<<"$OUT"; } \
  && ok "no registry row: refused, and the line says no fleet job clears it" \
  || bad "an unregistered repo's FAIL line names a job that does not reach it (rc=$RC calls=$(calls26)): $OUT"

echo "== chief main must require the reviewer's status BY NAME (ASK-7570) =="
# chief PR 703 merged one second after auto-merge was armed, with no verdict: main required
# validate and p1-gate only, and check 7 passed on any required check.
CHIEF="$(make_good_repo chief)"
OUT="$(STUB_GH_PROTECTION='only={"contexts":["validate","p1-gate"]}' run_preflight "$CHIEF")"
{ [ "$(STUB_GH_PROTECTION='only={"contexts":["validate","p1-gate"]}' pf_rc "$CHIEF")" != "0" ] \
    && grep -q '^FAIL branch-protection:.*does not require kipi/reviewer-approved;' <<<"$OUT"; } \
  && ok "chief without kipi/reviewer-approved is refused, and the line names only that check" \
  || bad "THE DEFECT: chief passed with no reviewer status required: $OUT"
for BODY in '{"contexts":["validate","p1-gate","kipi/reviewer-approved"]}' \
            '{"checks":[{"context":"validate"},{"context":"p1-gate"},{"context":"kipi/reviewer-approved"}]}'; do
  [ "$(STUB_GH_PROTECTION="only=$BODY" pf_rc "$CHIEF")" = "0" ] \
    && ok "chief with all three required passes: ${BODY%%:*}}" \
    || bad "chief with all three required was refused: $BODY"
done
[ "$(STUB_GH_PROTECTION='only={"contexts":["ci"]}' pf_rc "$GOOD")" = "0" ] \
  && ok "another repo keeps the old rule: any required check is enough" \
  || bad "the three names were asked of a repo that is not chief"

echo
echo "-------- $PASS passed, $FAIL failed --------"
[ "$FAIL" -eq 0 ] || exit 1
echo "PASS: no repo is entered until every named preflight check passes, and selection rotates"
