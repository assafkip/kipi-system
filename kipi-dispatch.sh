#!/usr/bin/env bash
# The heartbeat that keeps the Linear loop running with NO terminal open.
#
# WHY THIS EXISTS
# ---------------
# Every converge run before 2026-07-28 was typed by a human into an interactive
# session. `kipi work` and `converge` had no scheduler, unlike every other kipi
# job. So the loop only ran while someone watched it, which is not autonomy --
# it is a person standing in for a cron job. The founder's requirement, verbatim:
# "I want to make sure that I can actually, at the end of this session, close
# this terminal."
#
# Lives at REPO ROOT, not under q-system/. Instance automation inside the synced
# subtree gets deleted by `kipi update`'s rsync --delete (RULE-2026-06-30-A, and
# the scar: income scanners went dark for 6 days that way).
#
# LOOP EXITS (loop-exits.md -- an autonomous loop owns 2, 4, 7 at minimum)
#   2 turn cap      no number of live runs (RULE-2026-12-23-NORUNCAP). linear-lanes.sh
#                   says before every start whether disk and memory have room.
#   3 budget        one dispatch per heartbeat. The interval IS the rate limit.
#   4 wall clock    each converge carries --max-rounds; the reviewer is bounded
#                   at 2400s inside pr-review-agent.sh.
#   5 no progress   an issue moves to In Progress the moment the worker takes
#                   it, and ready() only returns backlog/unstarted -- so a
#                   dispatched issue excludes itself from the next heartbeat.
#   7 error thresh  the worker's own MAX_ATTEMPTS marks an issue stuck and
#                   stops picking it. This script does not second-guess that.
#   6 human interrupt  launchctl unload. Outside the loop, as it must be.
#
# WHAT PICKS THE WORK
# -------------------
# `kipi work` in DRY mode. Deliberately not a second Linear query: ready() lives
# in linear-worker.sh:197 (owner:sana, not owner:assaf, backlog/unstarted, has a
# DoR) and two readers of "ready" with drifting semantics is the exact defect
# class this repo keeps finding. One source of truth, asked politely.
set -uo pipefail

REPO="${KIPI_REPO:-/Users/assafkipnis/projects/kipi-system}"
# HARDCODED OFF $REPO, DELIBERATELY NOT AN ENV VAR. Every other path in this file
# takes a KIPI_* override for testability; this one must not. A variable here would
# be a documented way to aim the client-repo safety gate at /bin/true while every
# log line still read normally. The tests drive the real script and stub `gh` by
# prepending to PATH instead, which adds no knob to the shipped code.
PREFLIGHT="$REPO/q-system/.q-system/scripts/repo-preflight.sh"
# THE PRIVATE DISPATCH OVERLAY (ASK-3526). Client repos are dispatchable under
# RULE-2026-10-30-A, and preflight check 4 enters no repo whose row does not pin
# its remote. A client repo's remote carries the client's name, and this repo is
# public: client-name-guard.py blocked the first cut, which put four such pins in
# instance-registry.json. Same answer as that guard's own token list: the data
# lives outside the repo, here, in rows with the registry's shape. Read by
# fleet_candidates, slug_for_repo (repo-slug-lib.sh) and registry_facts
# (linear_registry.py), all through this one exported variable.
# DEFAULTED ONLY WHEN THE REGISTRY IS NOT OVERRIDDEN, so a test that points
# KIPI_DISPATCH_REGISTRY at a fixture never reads the founder's live overlay.
# A FUNCTION, SO THE SUITE CAN DRIVE IT (review of PR #577): inline, the
# hermeticity rule had no test, and inverting it passed every case.
dispatch_targets_default() {
  if [ -n "${KIPI_DISPATCH_TARGETS+x}" ]; then
    printf '%s' "$KIPI_DISPATCH_TARGETS"
  elif [ -z "${KIPI_DISPATCH_REGISTRY:-}" ]; then
    printf '%s' "$HOME/.config/kipi/dispatch-targets.json"
  fi
}
KIPI_DISPATCH_TARGETS="$(dispatch_targets_default)"
export KIPI_DISPATCH_TARGETS
LOG="$HOME/.config/kipi/dispatch.log"
# NO CAP ON THE NUMBER OF LIVE RUNS (RULE-2026-12-23-NORUNCAP). The one that stood here was
# 1, then 3, then the number of repos in the rotation (ASK-804, ASK-4008): a spend ceiling
# nobody set. What bounds the runs: disk and
# memory (CAPACITY-LANE), one run per issue, and no two runs in a repo that share files.
MAX_ROUNDS="${KIPI_DISPATCH_ROUNDS:-3}"
NOTIFY="${KIPI_NOTIFY:-$REPO/q-system/.q-system/scripts/slack-notify.sh}"
# Founder decision 2026-08-01: the converge/worker claude -p calls inherit this;
# unpinned they rode the interactive default (Fable) and burned quota on 2026-08-01.
export ANTHROPIC_MODEL="${KIPI_DISPATCH_MODEL:-claude-opus-5}"
# linear-worker.sh bills the plan on a hand `--issue` run (ASK-5847); this mark is
# how it tells a dispatched run, whose billing the API-key gate below decides.
export KIPI_WORKER_INVOKER=dispatcher

mkdir -p "$(dirname "$LOG")"
say() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> "$LOG"; }
page() { bash "$NOTIFY" "$1" >/dev/null 2>&1 || true; }
# Same notifier, but REPORTS whether it went out. page() ends in `|| true` on
# purpose -- a notifier must never take its caller down -- which makes it useless
# to a caller that has to know. Kept as a sibling rather than changing page()'s
# contract for the dozen sites that correctly do not care. Used by stale_check,
# which must not write a dedupe marker for a page that never arrived.
page_ok() { bash "$NOTIFY" "$1" >/dev/null 2>&1; }

# ONE PAGE PER STATE, NOT ONE PER HEARTBEAT (ASK-283, 2026-08-02).
# Audited across this file: four guards -- missing repo, unusable `date`, gh off
# PATH, Linear auth dead -- each name a PERMANENT condition and each had NO marker,
# on a 900s timer. That is 96 identical Slack lines a day per guard, and three of
# them can hold at once: ~288 pages a day, worse than the stale-checkout alert that
# actually got noticed. The loud one is rarely the worst one. The founder's
# own detect-act-learn rule already says one summary line, never one ping per
# finding. The cost of the noise is not annoyance, it is that it trains him to skim
# the channel, which is how the one page that matters gets missed.
#
# KEYED ON A HASH OF THE MESSAGE, not on the call site alone. A page whose CONTENT
# changed (different repo path, a different auth error) is a different state and
# must speak up; an unchanged state stays quiet until the re-ping window, so a
# problem still standing a day later is surfaced once more rather than forgotten.
# cksum, not md5/md5sum/shasum: it is POSIX and identical on both kernels this repo
# runs on, and nothing here is adversarial -- it only has to notice a change.
#
# THE MARKER IS WRITTEN ONLY ON DELIVERY. Same lesson the stale-check marker
# already carries: a failed page that still deduped would make the founder
# permanently silent about a live fault, which is strictly worse than a storm.
PAGE_REPING_SECONDS="${KIPI_PAGE_REPING_SECONDS:-86400}"

# CLEAR ON RECOVERY, or the dedupe becomes a guard that can never fire.
# Without this, a fault that heals and RECURS inside the re-ping window is silently
# suppressed: healthy runs never touch the marker, so the file still holds the old
# hash and the second occurrence -- a genuinely new event -- is swallowed. That is
# the same shape as launchd-health's 6h TTL on a 12h job, which this same audit
# flagged. linear-worker.sh already does clear-on-recovery and is the reference.
# Every page_once key below has a matching page_clear on its healthy path.
# ONE LOCK PRIMITIVE, used by BOTH page_once and page_clear, so a clear cannot
# interleave with a decision.
#
# THE CLAIM IS BASH'S OWN O_EXCL REDIRECT, NOT THE mkdir BINARY (ASK-3797).
# `( set -C; : > "$lock" )` is an open(O_CREAT|O_EXCL) done by bash itself, so
# the kernel decides the winner and no utility sits in between. The old claim was
# `mkdir "$lock"`, which is exclusive only if the mkdir program surfaces EEXIST.
# GNU and BSD mkdir do. uutils coreutils 0.10.0 (Ubuntu 26.04's mkdir, and now
# GitHub's ubuntu-latest) checks first, then creates and tolerates "already
# exists": two concurrent mkdirs both exited 0 in 480 of 500 rounds, and
# test-dispatch-stale-checkout.sh case 11 caught the duplicate page on 22 of 60
# runner runs. A directory left by the old code still counts as held (the
# redirect fails on it) and still ages out below (rmdir after rm fails).
#
# AN ORPHANED LOCK MUST AGE OUT. Treating any existing lock as a live holder
# meant a notifier killed between the mkdir and its cleanup -- launchd reaping the
# job, a reboot, a SIGKILL -- silenced that key PERMANENTLY. Reproduced: leave the
# dir behind and the next three runs page 0, 0, 0 while the log cheerfully reports
# "another dispatcher is already deciding it" with nobody there.
#
# The critical section is a stat, a notifier call and a small write, so anything
# still holding this after 300s is dead. That is well under the 900s heartbeat, so
# an orphan always self-clears before the next beat rather than needing a human.
page_lock() {
  local lock="$1" now lock_mtime lock_probe
  ( set -C; : > "$lock" ) 2>/dev/null && return 0
  now="$(date -u +%s)"
  lock_probe="$(stat -c %Y "$lock" 2>/dev/null)"
  case "$lock_probe" in ''|*[!0-9]*) lock_probe="" ;; esac
  [ -n "$lock_probe" ] || { lock_probe="$(stat -f %m "$lock" 2>/dev/null)"; case "$lock_probe" in ''|*[!0-9]*) lock_probe="" ;; esac; } # portability-lint-skip
  lock_mtime="$lock_probe"
  # An unreadable mtime means DO NOT REAP: skipping one page is recoverable,
  # stealing a live lock and double-paging is the bug this exists to prevent.
  if [ -n "$lock_mtime" ] && [ "$(( now - lock_mtime ))" -gt 300 ]; then
    say "page lock: reaping an orphaned lock at $lock ($(( now - lock_mtime ))s old; a notifier was killed mid-decision)"
    rm -f "$lock" 2>/dev/null || rmdir "$lock" 2>/dev/null || true
    ( set -C; : > "$lock" ) 2>/dev/null && return 0
  fi
  return 1
}

# CLEARS UNDER THE SAME LOCK. Unlocked, page_clear could run between page_once
# deciding to page and page_once WRITING its marker: the clear finds nothing to
# remove, the write lands a moment later, and a marker now describes a condition
# that has already recovered -- suppressing the next real episode for up to 24h.
# A marker outliving its condition, which is the orphaned-lock shape again.
#
# Taking the lock makes the two strictly ordered. If the lock is held we do NOT
# block a heartbeat waiting: log it and leave it, and the next healthy beat clears
# it. That bounds the stale-marker window to one heartbeat (<=15m) instead of the
# full 24h re-ping. That residual is deliberate and stated rather than hidden.
page_clear() {
  local key="$1" mark lock
  mark="$(dirname "$LOG")/paged-$key"
  lock="$mark.lock"
  # Nothing to clear and nobody mid-decision: stay cheap on the healthy path, which
  # is every single beat.
  [ -f "$mark" ] || [ -e "$lock" ] || return 0
  if ! page_lock "$lock"; then
    say "page state NOT cleared ($key): a notifier is mid-decision; the next healthy beat clears it"
    return 0
  fi
  if [ -f "$mark" ]; then
    rm -f "$mark" 2>/dev/null || true
    say "page state cleared: $key recovered, so a recurrence pages again immediately"
  fi
  rm -f "$lock" 2>/dev/null || true
}

page_once() {
  local key="$1" msg="$2" mark hash now prev stamp lock
  mark="$(dirname "$LOG")/paged-$key"
  hash="$(printf '%s' "$msg" | cksum | tr -d ' \n')"
  now="$(date -u +%s)"
  # READ-CHECK-WRITE UNDER ONE LOCK. Unlocked, two dispatchers both stat a missing
  # marker, both decide to page, and the founder gets the identical line twice --
  # a dedupe that produces duplicates is worse than none, because nobody re-checks it.
  # (Wording note: test-repo-preflight.sh case 8 word-matches this whole FILE,
  # comments included, for terms that would let a repo opt out of the preflight. A
  # few ordinary English words are therefore unusable in comments here. Reworded
  # rather than loosening a client-repo safety gate to suit my own prose. sp-cc67d834.)
  # page_lock's O_EXCL redirect is the atomic primitive (not mkdir: ASK-3797, see
  # page_lock); a lock we cannot take means another process is already handling
  # this exact key, so staying quiet is the correct answer.
  # AN ORPHANED LOCK MUST AGE OUT. The first cut treated any existing lock as a
  # live holder forever, so a notifier killed between the claim and its cleanup --
  # launchd reaping the job, a reboot, a SIGKILL -- silenced that key PERMANENTLY.
  # Reproduced: leave the dir behind and the next three runs page 0, 0, 0, while the
  # log cheerfully reports "another dispatcher is already deciding it" with nobody
  # there. A dedupe that becomes a permanent mute is worse than no dedupe, and it is
  # the same guard-that-can-never-fire shape this very audit flagged elsewhere --
  # introduced by the fix for the previous one.
  #
  # The critical section is a stat and a small write, so anything still holding this
  # after 300s is dead. That is far below the 900s heartbeat, so an orphan always
  # self-clears before the next beat rather than needing a human.
  lock="$mark.lock"
  if ! page_lock "$lock"; then
    say "page skipped ($key): another dispatcher is already deciding it"
    return 0
  fi
  # RELEASED EXPLICITLY AT EVERY EXIT, NOT BY A `trap ... RETURN`.
  # The trap form looked tidier and was broken: bash tears down the function's
  # locals before running the RETURN trap, so the release hit an unset variable
  # and `set -u` killed the whole dispatcher mid-page. It surfaced as four unrelated
  # test failures at once (a missing verdict, two missing log lines) because the
  # script simply stopped. Every exit that took the lock removes it by hand.
  if [ -f "$mark" ]; then
    prev="$(sed -n 1p "$mark" 2>/dev/null)"
    stamp="$(sed -n 2p "$mark" 2>/dev/null)"
    case "$stamp" in ''|*[!0-9]*) stamp=0 ;; esac
    if [ "$prev" = "$hash" ] && [ "$(( now - stamp ))" -lt "$PAGE_REPING_SECONDS" ]; then
      say "page suppressed ($key unchanged for $(( (now - stamp) / 60 ))m; re-pings after $(( PAGE_REPING_SECONDS / 3600 ))h)"
      rm -f "$lock" 2>/dev/null || true
      return 0
    fi
  fi
  if page_ok "$msg"; then
    printf '%s\n%s\n' "$hash" "$now" > "$mark" 2>/dev/null || true
  else
    say "page: $key did NOT go out; leaving the marker unset so the next heartbeat retries it"
  fi
  rm -f "$lock" 2>/dev/null || true
}

cd "$REPO" 2>/dev/null || {
  say "FATAL: repo not found at $REPO"
  page_once repo-missing "kipi dispatch: repo not found at $REPO -- the Linear loop is DEAD. Do: check the path in com.kipi.dispatch.plist."
  exit 1
}
page_clear repo-missing

# --- STALE-CHECKOUT REFUSAL (sp-c775b116) --------------------------------
# The loop runs the founder's WORKING TREE, and nothing kept it in sync with
# main. There is no `git pull` anywhere in this script. Observed 2026-07-30:
# merging PR #34 left this checkout at 1597eaf, so the loop would have gone on
# running the old Claude-only reviewer indefinitely while main carried the codex
# gate. It was fixed by hand twice in one session, which means every future merge
# silently depended on someone remembering.
#
# A DETECTOR, NOT A PULL -- and that is now a MEASURED position, not a default.
# An automatic `git merge --ff-only` was built here on 2026-08-02 and REMOVED the
# same night after three review rounds, each of which found a new way for it to
# lose data (ASK-284 carries the design and everything learned):
#   r1  ignored files are silently overwritten by a fast-forward. Measured: an
#       untracked-not-ignored collision ABORTS, an IGNORED one fast-forwards with
#       exit 0 and no reflog, and `ls-files --others --exclude-standard` cannot
#       see that class at all (3982 of them on this checkout).
#   r2  the backup added to fix r1 continued the merge when a copy FAILED, and the
#       lock added alongside it could silence an alert key forever.
# Each round was smaller and each still produced a new instance of the same class.
# That is a statement about the surface, not about care taken. Writing to a live
# working tree with no recovery path for an untracked file is not something to
# converge on at 3am; it gets designed on its own.
#
# What survives is the half with no write surface outside ~/.config/kipi: refuse,
# and page ONCE per episode instead of once per commit.
#
# REFUSE, not warn. This loop MERGES ITS OWN PRs and has no accepted-change
# signal, so building on superseded code and auto-merging the result is worse
# than resting until someone fast-forwards. Same posture as the reviewer's
# commit status: absent is not approved, and unstated HOLDS.
#
# A FAILED LOOKUP MUST NOT WEDGE THE LOOP. Refusal needs a POSITIVE answer that
# we are behind; a network blip, an auth prompt or a missing remote logs and
# proceeds. Two different safe directions, deliberately: fail closed on
# staleness, fail open on not knowing.
stale_check() {
  local local_head remote_head base
  # Bounded by hand: macOS ships no `timeout`, and an unbounded fetch inside a
  # 15-minute launchd job is how a heartbeat becomes a stuck process.
  ( git fetch --quiet origin main 2>/dev/null ) &
  local fetch_pid=$! waited=0
  while kill -0 "$fetch_pid" 2>/dev/null && [ "$waited" -lt 60 ]; do
    sleep 1; waited=$((waited + 1))
  done
  if kill -0 "$fetch_pid" 2>/dev/null; then
    kill "$fetch_pid" 2>/dev/null || true
    say "stale-check: fetch exceeded 60s, proceeding without a freshness answer"
    return 0
  fi
  wait "$fetch_pid" 2>/dev/null || {
    say "stale-check: git fetch failed, proceeding (cannot distinguish stale from offline)"
    return 0
  }
  local_head="$(git rev-parse HEAD 2>/dev/null)" || return 0
  remote_head="$(git rev-parse origin/main 2>/dev/null)" || return 0
  [ -n "$local_head" ] && [ -n "$remote_head" ] || return 0
  # Recovery is a DEFINITIVE not-behind answer, so the next episode pages at once.
  # Deliberately not on the fetch-failed paths above: offline is not proof of health.
  [ "$local_head" != "$remote_head" ] || { page_clear stale-checkout; return 0; }
  # THE PREDICATE IS "does origin/main hold commits this tree lacks", NOT "is HEAD
  # an ancestor of origin/main". Codex round 2 on PR #47 called the ancestor form a
  # major, and it was right: --is-ancestor is FALSE for a DIVERGED tree, so the
  # first version ran happily on a checkout missing origin/main's newest control
  # code. I had captured that as a deliberate trade (sp-18cd7843) on the grounds
  # that refusing would wedge a session holding local commits. That reasoning was
  # backwards. The commonest way to diverge is a merge of this very branch: after
  # PR #47 lands, origin/main gains a merge commit while this tree keeps the
  # unmerged parent -- diverged AND substantively behind. So the dangerous case was
  # the LIKELY case, not an edge.
  #
  # rev-list HEAD..origin/main counts exactly what is missing here, and it is 0 for
  # both "equal" and "ahead-only". Ahead still runs: an agent commits locally
  # before it opens a PR, and refusing there would wedge the loop on its own work.
  base="$(git rev-list --count "$local_head..$remote_head" 2>/dev/null || echo 0)"
  case "$base" in ''|*[!0-9]*) return 0 ;; esac   # unparseable count = no answer = run
  [ "$base" -gt 0 ] || { page_clear stale-checkout; return 0; }
  say "STALE: origin/main holds $base commit(s) this checkout lacks (HEAD ${local_head:0:7}, origin/main ${remote_head:0:7}). Dispatching would run superseded control code and auto-merge the result."

  # ONE PAGE PER STALE EPISODE, NOT ONE PER COMMIT.
  # The measured complaint: 19 refusing cycles overnight sent 9 Slack pages, one
  # for every new commit that landed on main while the checkout sat behind. The
  # per-sha dedupe that produced those 9 was working exactly as written -- the key
  # was simply wrong. It treated "origin/main moved again" as a new fault, when the
  # fault is one unchanged thing: THIS CHECKOUT IS BEHIND AND CANNOT DISPATCH.
  #
  # So the key is a constant and the MESSAGE carries no volatile detail. Counts and
  # shas go to the log, which is free, not to the founder's phone, which is not.
  # page_clear on the healthy path below turns a recovery into silence and makes the
  # NEXT episode page immediately, which is what a per-sha key was reaching for.
  # A MERGE MID-TICK IS NOT AN OUTAGE (ASK-7444). Measured 2026-12-20 to 12-21: 4
  # ticks and 15 passes lost in 24 h, each to a PR that merged while the tick ran,
  # and each filed this page into Sana's queue (ASK-7130). The verdict tells
  # kipi-dispatch-pinned.sh to advance the checkout and run the pass again; when it
  # says it will (KIPI_DISPATCH_STALE_RETRY=1) there is nothing to page about yet.
  [ -z "${KIPI_DISPATCH_PASS_FILE:-}" ] || printf 'stale=1 entered= repos=0 dispatched=\n' > "$KIPI_DISPATCH_PASS_FILE" 2>/dev/null || true
  if [ "${KIPI_DISPATCH_STALE_RETRY:-0}" = "1" ]; then
    say "stale-check: the pinned wrapper advances the checkout and runs this pass again; no page"
    return 1
  fi
  page_once stale-checkout "kipi dispatch: paused -- this checkout is behind origin/main, so it will not dispatch (it would run superseded control code and auto-merge the result). Do: cd $REPO && git merge --ff-only origin/main. The loop resumes by itself once the checkout is current."
  return 1
}
stale_check || exit 0

# `pgrep -c` exits 1 with no match, which under `set -e` would look like failure
# and under a bare assignment yields an empty string. Force a number.
# COUNTS DISPATCH'S OWN RE-REVIEW CHILDREN -- AND ONLY ITS OWN.
#
# A dispatch does not always launch a converge. On a reviewer redrive it launches
#   bash .../pr-review-agent.sh <PR> --issue ASK-nnn --post
# which a `converge.sh --issue` pattern never matched, so those children spent a
# `claude -p` pair outside the cap.
#
# WIDENING THE pgrep PATTERN TO MATCH THEM WAS WRONG, AND IT STOPPED DISPATCH IN
# PRODUCTION. Measured 2026-08-14T23:46:15Z, first tick after arming:
#   skip: 5 converge run(s) live, cap 3
# There were ZERO converges. All five were pr-review-agent processes belonging to
# an interactive session reviewing PRs by hand. pgrep reads the machine-wide
# process table and cannot tell dispatch's child from anyone else's, so ordinary
# review work became a hard block on the whole loop. That is strictly worse than
# the under-count it replaced: the old bug leaked some spend, this one dispatched
# nothing at all.
#
# So the two populations are counted from the two sources that can actually
# identify them:
#   - CONVERGES via the process table, because a hand-run converge SHOULD count -- it is real
#     work in a repo;
#   - RE-REVIEWS via the ledger, because only dispatch writes it, so a row there
#     is by construction a child dispatch launched.
# A third party's review is in neither, which is the point.
# ONE RUN IS ONE, NOT ONE PER SUBSHELL: bash forks for every $(...) and pipe, and each fork shows
# the same command line. pgrep said 12 on 2026-12-23; 7 ran a minute later. So a match whose parent matches
# too is not counted. The pattern goes in by environment, or awk would match its own arguments.
LIVE_PATTERN="${KIPI_DISPATCH_LIVE_PATTERN:-^([^ ]*/)?bash ([^ ]*/)?converge[.]sh --issue}"

live_converges() {
  local conv rr pid issue repo
  conv="$(ps -axo pid=,ppid=,command= 2>/dev/null | LIVE_RE="$LIVE_PATTERN" awk '
    { pid = $1; up[pid] = $2; line = $0; sub(/^ *[0-9]+ +[0-9]+ +/, "", line); if (line ~ ENVIRON["LIVE_RE"]) hit[pid] = 1 }
    END { for (p in hit) if (!(up[p] in hit)) n++; print n + 0 }')"
  conv="${conv:-0}"
  rr=0
  if [ -f "$LIVE_LEDGER" ]; then
    while IFS=$'\t' read -r pid issue repo; do
      case "$pid" in ''|*[!0-9]*) continue ;; esac
      kill -0 "$pid" 2>/dev/null || continue
      # Only the re-review shape; a dispatch-launched converge is already in conv.
      ps -p "$pid" -o args= 2>/dev/null | grep -q 'pr-review-agent' || continue
      ps -p "$pid" -o args= 2>/dev/null | grep -qE -- "--issue $issue([[:space:]]|\$)" || continue
      rr=$((rr + 1))
    done < "$LIVE_LEDGER"
  fi
  printf '%s' "$((conv + rr))"
}

# --- PER-REPO CONCURRENCY (sp-e45251f7) --------------------------------------
# WHY THE GLOBAL CAP WAS 1, AND WHY THIS IS THE HONEST WAY TO RAISE IT.
#
# com.kipi.dispatch pinned KIPI_DISPATCH_MAX=1 with a written precondition:
# "Raise this only once dispatch is file-disjointness aware." That was correct.
# The dispatcher picks by READINESS and has no idea which files an issue touches,
# so two concurrent runs IN ONE REPO can land on the same file -- observed
# 2026-07-28, ASK-223 editing the same linear-worker.sh region as the live
# ASK-222. Unattended, that yields conflicted PRs, which is worse than half the
# throughput.
#
# TWO RUNS IN DIFFERENT REPOS CANNOT CONFLICT. They share no working tree, no
# branch namespace and no file. So the conflict argument -- the whole reason the
# cap was 1 -- says nothing about cross-repo concurrency. This makes the rule
# structural instead of numeric: the GLOBAL cap becomes a spend ceiling, and
# a BUSY-REPO PREFERENCE is applied where a repo is chosen: a repo with a live
# run is deprioritised, and taken only when it is the only candidate.
#
# NOT A GUARANTEE, AND THE WORDING MATTERS (codex major, PR #163 r2). An earlier
# version of this comment said "at most ONE live run per repo is enforced", which
# the fallback below plainly does not do. A safety claim in a comment that the
# code does not keep is how the next person reasons themselves into raising the
# cap. What is enforced is the preference plus the GLOBAL cap; same-repo overlap
# is possible when only one repo is dispatchable, and that is ASK-811.
#
# This deliberately does NOT unlock same-repo concurrency. File-disjointness is
# still unbuilt, and sp-f3a2ad81 shows why the obvious version is not enough:
# capability-manifest.json WAS a magnet file every test-adding issue appended
# to (resolved 2026-08-29: it is a per-declaration fragment directory now),
# so a naive disjointness rule would serialize the whole board on it anyway
# (sp-4caf5d7b measured 19 of 22 conflicting PRs conflicting on that one file).
# Cross-repo is the slice that is safe TODAY, on the conflict argument's own terms.
#
# WHY A LEDGER AND NOT pgrep. The converge argv is `./kipi converge --issue N`;
# the target repo crosses as the KIPI_TARGET_REPO env var, which converge.sh
# inherits. Environment is not in the process command line, so pgrep can count
# live runs but CANNOT attribute one to a repo. Recording the pair at launch is
# what makes the question answerable at all.
LIVE_LEDGER="${KIPI_DISPATCH_LIVE_LEDGER:-$HOME/.config/kipi/dispatch-live.tsv}"

# A pid alone is not proof: pids are reused, and a recycled pid pointing at some
# unrelated process would hold a repo hostage forever. Both halves must agree --
# the pid is alive AND that pid is still the converge for that issue.
live_repos() {
  [ -f "$LIVE_LEDGER" ] || return 0
  local pid issue repo
  while IFS=$'\t' read -r pid issue repo; do
    case "$pid" in ''|*[!0-9]*) continue ;; esac
    [ -n "$repo" ] || continue
    kill -0 "$pid" 2>/dev/null || continue
    # BOUNDED, because ASK-10 is a prefix of ASK-100 (codex minor, PR #163).
    # A plain substring match let a live ASK-100 converge satisfy the identity
    # check for a dead ASK-10 row, marking the wrong repo busy until the real
    # process exited. The id must be followed by whitespace or end-of-line.
    ps -p "$pid" -o args= 2>/dev/null | grep -qE -- "--issue $issue([[:space:]]|\$)" || continue
    printf '%s\n' "$repo"
  done < "$LIVE_LEDGER"
}

# Append-only at launch; compacted here so a long-lived box does not grow the
# file without bound. Compaction rewrites via temp+rename so a reader never sees
# a torn file.
# A FAILED LEDGER WRITE IS NOT A SUCCESSFUL ONE (codex major, PR #163 r1).
#
# This ended in `|| true`, which is the right instinct for a notifier and the
# wrong one here. An unwritten row means the run is invisible to live_repos(),
# which silently DISABLES the per-repo exclusion for that repo -- the guard is
# off and nothing says so. Read-only .config, a full disk, or a bad permission
# all produce exactly that, quietly.
#
# It still must not take dispatch down: the run has already been launched and
# killing the script here would strand it. So the write is checked, and a failure
# is made LOUD instead of fatal.
#
# AND THE PAGE SAYS WHAT IS ACTUALLY TRUE (codex major, PR #163 r2). An earlier
# version of this text promised "dispatch will refuse to enter any repo until it
# finishes", which was true of the unattributed-run HALT that used to sit in the
# selection loop. That halt was removed -- it broke test-dispatch-liveness 6a and
# turned one hand-run converge into a fleet-wide stall -- and the promise was left
# behind. A page that describes a guard which no longer exists is worse than no
# page: it is read at the exact moment someone is deciding whether to act. The
# honest consequence is that the repo may be picked again.
record_live_run() {
  local pid="$1" issue="$2" repo="$3"
  mkdir -p "$(dirname "$LIVE_LEDGER")" 2>/dev/null || true
  if ! printf '%s\t%s\t%s\n' "$pid" "$issue" "$repo" >> "$LIVE_LEDGER" 2>/dev/null; then
    say "LEDGER WRITE FAILED for $issue in $repo ($LIVE_LEDGER): this run is unattributed, so the busy-repo preference cannot see it and that repo may be picked again"
    page "kipi dispatch: could not record a live run to $LIVE_LEDGER. The busy-repo preference is blind to $issue, so its repo can be picked again and two agents may land on the same files. Do: check permissions and free space on that path."
    return 1
  fi
}

compact_live_ledger() {
  [ -f "$LIVE_LEDGER" ] || return 0
  local tmp pid issue repo
  tmp="$(mktemp "${LIVE_LEDGER}.XXXXXX")" || return 0
  while IFS=$'\t' read -r pid issue repo; do
    case "$pid" in ''|*[!0-9]*) continue ;; esac
    kill -0 "$pid" 2>/dev/null || continue
    # BOUNDED, because ASK-10 is a prefix of ASK-100 (codex minor, PR #163).
    # A plain substring match let a live ASK-100 converge satisfy the identity
    # check for a dead ASK-10 row, marking the wrong repo busy until the real
    # process exited. The id must be followed by whitespace or end-of-line.
    ps -p "$pid" -o args= 2>/dev/null | grep -qE -- "--issue $issue([[:space:]]|\$)" || continue
    printf '%s\t%s\t%s\n' "$pid" "$issue" "$repo" >> "$tmp"
  done < "$LIVE_LEDGER"
  mv -f "$tmp" "$LIVE_LEDGER" 2>/dev/null || rm -f "$tmp" 2>/dev/null || true
}

# The issues live in ONE repo, comma-joined, for parallel_eligibility.py
# (RULE-2026-12-15-PARALLEL). Same two-halves identity check as live_repos: a
# recycled pid must not make a dead issue look live and block a disjoint one.
live_issues_in() {
  [ -f "$LIVE_LEDGER" ] || return 0
  local want="$1" pid issue repo out=""
  while IFS=$'\t' read -r pid issue repo; do
    case "$pid" in ''|*[!0-9]*) continue ;; esac
    [ "$repo" = "$want" ] || continue
    kill -0 "$pid" 2>/dev/null || continue
    ps -p "$pid" -o args= 2>/dev/null | grep -qE -- "--issue $issue([[:space:]]|\$)" || continue
    case ",$out," in *",$issue,"*) continue ;; esac
    out="${out:+$out,}$issue"
  done < "$LIVE_LEDGER"
  printf '%s' "$out"
}
# --- END PER-REPO CONCURRENCY ---
# The marker is load-bearing, not decoration. test-dispatch-per-repo-concurrency.sh
# cuts this block out of THIS file and sources it, so the test exercises shipped
# code instead of a copy that can drift green. Delimiting on `^}$` would have
# ended the cut at the first function; it silently captured one of three.

# --- FLEET SELECTION (finding-8 and finding-9) ----------------------------
# 18 ready owner:sana issues sit across 14 projects and no worker can pick them up,
# because exactly one dispatch job exists fleet-wide and it is bound to this
# checkout. Letting this script iterate the registry closes that gap and, done
# naively, aims an unattended self-merging loop at client_d, client_c and
# client_b -- CLIENT repos. So selection is two things that must both hold:
# a preflight every candidate has to pass, and a rotation so no repo starves.
#
# THE HOME REPO IS A STRUCTURAL CLASS, NOT A SETTING. Below, a candidate is
# preflighted unless its path equals $REPO -- the checkout this script is running
# out of, which is not "entered" at all and is already gated by stale_check() a few
# dozen lines up. That distinction is a path equality, so no env var, flag or
# registry field can move a repo into the ungated class. It is the only branch
# around the preflight and it cannot be reached by configuration.

# THE WHOLE TURN, UNDER ONE LOCK (codex finding-4). cursor_set's own lock only
# serialises the WRITE, so two overlapping heartbeats could both read the same
# cursor, both select the same next repo, and both then write the identical value
# -- a lock that made the race invisible instead of preventing it. Read, select
# and advance have to be one transaction, so the turn is what gets locked.
#
# STALE LOCKS ARE REAPED, not waited on. A dispatcher killed mid-turn (launchd
# reaping the group, a reboot) would otherwise wedge the whole fleet forever,
# which is a worse failure than the duplicate turn this prevents.
# THE PASS VERDICT (ASK-4008). kipi-dispatch-pinned.sh runs this script up to once
# per rotation repo per tick, so every free repo gets work instead of one repo a
# tick. It needs to know, after each pass, whether the pass entered a repo. One
# writer, this function, called from the turn lock EXIT trap; one reader, the
# loop. Written only when the loop asks (KIPI_DISPATCH_PASS_FILE), so a run by
# hand writes nothing. An exit BEFORE the turn is taken (daily cap, memory gate,
# stale checkout, a busy turn) writes no verdict, and the loop reads that as stop.
PASS_ENTERED=""; PASS_DISPATCHED=""; PASS_REPOS=0; PASS_PID=""; PASS_REFUSED=""; PASS_ASK_ON=""
pass_verdict_write() {
  [ -n "${KIPI_DISPATCH_PASS_FILE:-}" ] || return 0
  # pid: the converge this pass started, so the next pass of the tick can tell
  # whether its worktree is on the disk yet (capacity_lanes_free).
  # refused: the issue a capacity pass's parallel gate turned down, so the next
  # capacity pass offers a different one (ASK-7444). Written only when set, so
  # every other verdict keeps the exact line test-dispatch-fill-verdict.sh pins.
  # ask_on=1: the repo stays in the tick, because refused names every ticket that cannot start: each
  # ready one that conflicts with a live one, or the one ticket_not_started() was called for.
  printf 'entered=%s repos=%s dispatched=%s pid=%s%s\n' "$PASS_ENTERED" "$PASS_REPOS" "$PASS_DISPATCHED" "$PASS_PID" \
    "${PASS_REFUSED:+ refused=$PASS_REFUSED${PASS_ASK_ON:+ ask_on=1}}" \
    > "$KIPI_DISPATCH_PASS_FILE" 2>/dev/null || true
}
# ONE TICKET THAT DOES NOT START IS NOT THE REPO'S ANSWER (ASK-7444). 2026-12-24T15:32:06Z: a branch
# refusal of ASK-7444 left the verdict at "entered" alone, which says that the repo has nothing. The
# tick left kipi-system out with 10 lanes free and 120 ready tickets. So every exit below the pick
# that concerns one ticket says this first; the pick with nothing ready is the one exit that does not.
ticket_not_started() { PASS_REFUSED="$NEXT"; PASS_ASK_ON=1; }
turn_lock() {
  local LOCK="${KIPI_DISPATCH_TURNLOCK:-$HOME/.config/kipi/dispatch-turn.lock}"
  # THE OWNER MARKER SITS BESIDE THE LOCK, NEVER INSIDE IT (ASK-3915, PR #635
  # round 1). Every dispatcher copy older than this one reaps a stale lock with a
  # bare rmdir, which refuses a directory that is not empty. A marker inside meant
  # a holder killed mid-turn (a reboot, launchd reaping the group) left a lock the
  # old reaper could never clear: measured on f3a0c0f3, a 298-day-old lock still
  # DENIED every turn, silently. The dispatcher's pinned checkout advances to
  # origin/main on every tick (kipi-dispatch-pinned.sh), so an old and a new copy
  # share this path only across a merge or a rollback, which is exactly when a
  # wedge would land. Beside the lock, the directory stays empty, and either copy
  # can reap it. The cost, for that window only: an old copy's unconditional rmdir
  # can now remove a new holder's empty directory. The marker still holds the turn
  # against every new copy, so only another old copy can walk in (ASK-3978).
  local OWNER="$LOCK.owner"
  mkdir -p "$(dirname "$LOCK")" 2>/dev/null || true
  local now p probe age reaped
  now="$(date -u +%s)"
  # STALE LOCKS ARE REAPED BY AGE, the marker first and then the directory, each by
  # its own mtime. A marker with no directory is what an older copy leaves when it
  # reaps the directory alone, and it must age out too, or this copy is the one
  # that wedges.
  _turn_lock_mtime() {  # digits, or nothing when the mtime cannot be read
    local m
    # PORTABILITY, AND IT IS NOT COSMETIC. The first cut was
    #   mtime="$(stat -f %m "$LOCK" || stat -c %Y "$LOCK" || echo "$now")"
    # which is correct on BSD/macOS and CRASHES THE CALLER on GNU/Linux. GNU -f
    # is --file-system and takes no format argument, so %m is read as a FILE
    # operand: stat errors on %m, still prints a filesystem block for $LOCK on
    # stdout, and exits 1. The nonzero exit then runs the || fallback whose output
    # is APPENDED, so mtime became multi-line junk and `$(( now - mtime ))` died
    # with "File: unbound variable" -- and under `set -u` that is FATAL for a
    # non-interactive shell. turn_lock therefore killed the whole dispatcher
    # instead of returning 1, every time the lock directory already existed.
    # It passed on macOS and failed only in CI, which is exactly the shape a
    # portability bug takes.
    #
    # GNU form FIRST, each candidate validated as digits before it is used, and
    # an unreadable mtime means DO NOT REAP -- keeping a lock we cannot age is
    # safe (one skipped turn), reaping one we guessed at is not.
    m="$(stat -c %Y "$1" 2>/dev/null)"
    case "$m" in ''|*[!0-9]*) m="" ;; esac
    # The BSD arm OF the two-kernel branch described above, reached only after the GNU
    # form returned no digits. Deliberate, not an oversight, hence: portability-lint-skip
    [ -n "$m" ] || { m="$(stat -f %m "$1" 2>/dev/null)"; case "$m" in ''|*[!0-9]*) m="" ;; esac; } # portability-lint-skip
    printf '%s' "$m"
  }
  for p in "$OWNER" "$LOCK"; do
    [ -e "$p" ] || continue
    probe="$(_turn_lock_mtime "$p")"
    [ -n "$probe" ] || continue
    age=$(( now - probe ))
    if [ "$age" -gt 3600 ]; then
      # RE-STAT RIGHT BEFORE THE UNLINK, AND LOG AFTER IT (ASK-3978, PR #635 round 2).
      # The age was read a moment ago. If another dispatcher reaped this path and
      # won the turn in between, the path now holds ITS fresh marker, and unlinking
      # that leaves the winner a lock it will not release, so every turn is DENIED
      # for an hour with nothing alive holding it. Only the path whose mtime is
      # still the one that was measured is removed, and nothing slow (the log
      # write was) sits between that check and the unlink.
      if [ "$(_turn_lock_mtime "$p")" = "$probe" ]; then
        # The log says what happened, not what was tried (PR #639 round 1): a lock
        # dir that is not empty refuses rmdir, and a dispatcher wedged behind it
        # must not report a clean reap every tick.
        reaped=""
        if [ -d "$p" ]; then rmdir "$p" 2>/dev/null && reaped=1; else rm -f "$p" 2>/dev/null; [ -e "$p" ] || reaped=1; fi
        if [ -n "$reaped" ]; then
          say "turn-lock: reaped a stale ${p##*/} (${age}s old)"
        else
          say "turn-lock: a stale ${p##*/} (${age}s old) could NOT be removed; every turn is denied until it is"
        fi
      fi
    fi
  done
  mkdir "$LOCK" 2>/dev/null || return 1
  # THE TURN IS WON BY AN O_EXCL CREATE, NOT BY mkdir (ASK-3915, the ASK-3968 cure).
  # uutils coreutils mkdir (Ubuntu 26.04, GitHub's ubuntu-latest since 2026-11-01)
  # checks the path, then treats EEXIST as success, so two racers can both pass the
  # mkdir above. Only one can create the owner marker under `set -C`; the other lost
  # the turn and returns 1 without touching the lock it does not own. A marker that
  # cannot be written at all also returns 1: a skipped turn is safe, a shared one is
  # the defect. On this Mac mkdir is BSD /bin/mkdir, which is exclusive already.
  if ! ( set -C; printf 'pid=%s\n' "$$" > "$OWNER" ) 2>/dev/null; then
    return 1
  fi
  TURN_LOCK_DIR="$LOCK"
  # RELEASED ONLY BY ITS OWNER (PR #635 round 1). A turn can outlive the reap
  # window, because `kipi work` runs inside it. The holder reaped that way must not
  # delete the lock the reaper now holds, or a third dispatcher walks in mid-turn.
  # So the release reads the marker first and touches nothing that is not its own.
  # The pass verdict rides the same trap (ASK-4008): bash keeps one EXIT trap,
  # and every exit after the turn is taken is a repo-level outcome the fill loop
  # in kipi-dispatch-pinned.sh must hear about.
  trap 'pass_verdict_write; [ "$(cat "$TURN_LOCK_DIR.owner" 2>/dev/null)" = "pid=$$" ] && { rm -f "$TURN_LOCK_DIR.owner" 2>/dev/null; rmdir "$TURN_LOCK_DIR" 2>/dev/null; }; true' EXIT
  return 0
}

# The cursor's ONLY writer. Finding-12 rejected storing this in attempts-ledger.py
# and the reason generalises: a plain read-then-write from two overlapping
# heartbeats loses an update, which is the exact race attempts-ledger.py exists to
# prevent. So the file gets one writer, the holder of the turn lock (won by an
# O_EXCL owner marker, because macOS ships no flock(1) and uutils mkdir is not
# exclusive under a race, ASK-3915), and a rename rather than a truncating write
# so no reader ever sees a half-written name.
cursor_set() {
  local name="$1"
  local CURSOR_FILE="${KIPI_DISPATCH_CURSOR:-$HOME/.config/kipi/dispatch-cursor}"
  mkdir -p "$(dirname "$CURSOR_FILE")" 2>/dev/null || true
  # NO SECOND LOCK HERE. This used to take its own mkdir lock, which was both
  # redundant and dangerous: turn_lock already serialises the entire
  # read-select-advance, and a dispatcher killed between creating this inner lock
  # and removing it left a directory nothing ever reaped. Every later heartbeat
  # then waited 5s, failed to advance, and re-picked the same repo forever --
  # starving exactly the repos round-robin exists to protect. One lock, held by
  # the turn, is the whole transaction.
  printf '%s' "$name" > "$CURSOR_FILE.tmp.$$" || return 1
  mv -f "$CURSOR_FILE.tmp.$$" "$CURSOR_FILE" || return 1
}

cursor_get() {
  local CURSOR_FILE="${KIPI_DISPATCH_CURSOR:-$HOME/.config/kipi/dispatch-cursor}"
  cat "$CURSOR_FILE" 2>/dev/null || true
}

# Emits `name<TAB>path<TAB>expected_remote`, home first.
#
# OPT-IN IS DEFAULT OFF, AND STRICTLY SO: a row joins the fleet only when it
# carries dispatch.enabled === true (JSON boolean). A missing dispatch key, false,
# the string "true", or 1 all mean NO.
#
# The registry shipped with all 23 rows off, which was the correct state to ship the
# dangerous piece in. Two are now on: ktlyst and interview-coach (ASK-754). Stating
# the count here was a comment that had to be edited the first time anyone used the
# feature it describes, so it names the opted-in rows instead -- and the authority is
# the registry, not this line. Opt-in is still consent and never safety:
# repo-preflight.sh is what decides whether entering one is safe NOW. Client
# engagement repos are entered like any other repo since RULE-2026-10-30-A, which
# superseded the 2026-08-13 refusal; they pass the same preflight checks or stay out.
fleet_candidates() {
  local registry="${KIPI_DISPATCH_REGISTRY:-$REPO/instance-registry.json}"
  printf '%s\t%s\t%s\n' "$(basename "$REPO")" "$REPO" ""
  [ -f "$registry" ] || { say "fleet: no registry at $registry, home repo only"; return 0; }
  python3 - "$registry" "$REPO" "${KIPI_DISPATCH_TARGETS:-}" <<'PY'
import json, sys
reg, home, overlay = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    data = json.load(open(reg))
except Exception:
    sys.exit(0)          # an unreadable registry means home only, never "everything"
# The private overlay (KIPI_DISPATCH_TARGETS, see the top of this file) has the
# registry's shape. An unreadable overlay adds nothing. A path the PUBLIC registry
# records as explicitly off (enabled: false, a decision with a reason) is never
# switched on from the overlay: a recorded decision is not overridden silently.
# Paths compare by realpath, as slug_for_repo and registry_facts do: the first
# cut compared strings, so a trailing slash in the overlay undid a recorded OFF.
import os
def real(p):
    try:
        return os.path.realpath(p)
    except Exception:
        return p
def opted(e):
    d = e.get("dispatch")
    return isinstance(d, dict) and d.get("enabled") is True and bool(e.get("path"))
rows = list(data.get("instances", []))
off = {real(e["path"]) for e in rows if e.get("path")
       and isinstance(e.get("dispatch"), dict) and e["dispatch"].get("enabled") is False}
extra = []
if overlay:
    try:
        extra = [e for e in json.load(open(overlay)).get("instances", [])
                 if isinstance(e, dict) and opted(e) and real(e["path"]) not in off]
    except Exception:
        extra = []
# An opted-in registry row with no pin takes the overlay's pin for the same path,
# so the three readers agree on the remote preflight is handed.
pins = {real(e["path"]): e["dispatch"].get("expected_remote", "") for e in extra}
seen = set()
for e in rows + extra:
    if not isinstance(e, dict) or not opted(e):
        continue
    p = e["path"]
    r = real(p)
    if p == home or r in seen:
        continue
    seen.add(r)
    remote = e["dispatch"].get("expected_remote") or pins.get(r, "")
    print("%s\t%s\t%s" % (e.get("name", ""), p, remote))
PY
}

# Registry order, rotated to start just after the last repo that took a turn.
#
# WHY NOT REGISTRY ORDER (finding-9). Under a plain registry-order scan the head of
# the list is whichever repo has work, and this checkout nearly always does. A
# later client repo is then not merely served late, it is NEVER reached. The cursor
# records who last consumed a turn so the next cycle starts after them, which
# bounds the wait for any repo at one full rotation.
rotation() {
  local cur; cur="$(cursor_get)"
  local -a rows=(); local line
  while IFS= read -r line; do [ -n "$line" ] && rows+=("$line"); done < <(fleet_candidates)
  local n=${#rows[@]}
  [ "$n" -gt 0 ] || return 0
  local start=0 i rowname
  if [ -n "$cur" ]; then
    i=0
    while [ "$i" -lt "$n" ]; do
      rowname="${rows[$i]%%	*}"
      if [ "$rowname" = "$cur" ]; then start=$(( (i + 1) % n )); break; fi
      i=$((i + 1))
    done
  fi
  i=0
  while [ "$i" -lt "$n" ]; do
    printf '%s\n' "${rows[$(( (start + i) % n ))]}"
    i=$((i + 1))
  done
}

# THE CONSUMER OF A REFUSAL THAT DOES NOT HEAL (ASK-3958). Before this, a refused
# repo got one log line per tick and nothing else: 469 identical lines for one repo
# in one run, and no ticket. dispatch-refusals.py keeps each repo+check's
# first-refused time (its only writer) and says DUE once the check has been refused
# for 12h, above the 7.6h longest transient measured. page_once files ONE alert
# ticket per repo+check through slack-notify.sh, which pages nobody. A pass clears
# the key, so a recurrence files again. A `kill-switch` refusal is a decision, not
# a fault, so dispatch-refusals.py records and files nothing for it (PR #681 r1).
#
# Called with the preflight output to record a refusal, or with an empty third
# argument to record a pass. EVERY LINE GOES TO THE LOG OR NOWHERE, never stdout:
# pick_list's stdout IS the rotation, so a stray line here would become a repo.
REFUSALS_PY="$REPO/q-system/.q-system/scripts/dispatch-refusals.py"
REFUSALS_FILE="${KIPI_DISPATCH_REFUSALS:-$HOME/.config/kipi/dispatch-refusals.tsv}"
refusal_note() {  # refusal_note <name> <path> <preflight-output-or-empty>
  local name="$1" path="$2" out="$3" key tag check detail
  if [ ! -f "$REFUSALS_PY" ]; then
    # Said on the refused path only. A silent return here is how the first test
    # run of this consumer passed 11h and filed nothing at 13h: the helper was
    # missing and nothing said so.
    [ -z "$out" ] || say "refusal consumer MISSING at $REFUSALS_PY; $name's refusal is logged but nothing will file it"
    return 0
  fi
  # page_once keys are file names: a registry name may hold a space.
  key="$(printf '%s' "$name" | tr -c 'A-Za-z0-9_.-' '_')"
  if [ -z "$out" ]; then
    # The healthy path runs on every pass of every tick, so stay out of python
    # unless this repo has a refusal on record.
    [ -f "$REFUSALS_FILE" ] && grep -qF "$name	" "$REFUSALS_FILE" 2>/dev/null || return 0
    while read -r tag check; do
      [ "$tag" = CLEARED ] && page_clear "preflight-$key-$check"
    done < <(KIPI_DISPATCH_REFUSALS="$REFUSALS_FILE" python3 "$REFUSALS_PY" passed "$name" 2>>"$LOG")
    return 0
  fi
  local -a checks=()
  while read -r check; do [ -n "$check" ] && checks+=("$check"); done \
    < <(printf '%s\n' "$out" | sed -n 's/^FAIL \([A-Za-z0-9_-]*\):.*/\1/p' | sort -u)
  [ "${#checks[@]}" -gt 0 ] || checks=("unnamed")
  while read -r tag check; do
    case "$tag" in
      CLEARED) page_clear "preflight-$key-$check" ;;
      DUE)
        detail="$(grep -m1 "^FAIL $check:" <<<"$out" | cut -c1-300)"
        # No hour count in the text: page_once keys its dedupe on a hash of the
        # message, and a number that grows each tick would file a new ticket each tick.
        page_once "preflight-$key-$check" "kipi dispatch: preflight has refused $name ($path) on check '$check' for ${KIPI_DISPATCH_REFUSAL_HOURS:-12}h or more, so no ticket in that repo can be picked until it passes. ${detail:-FAIL $check}. Do: fix that check in $path (the FAIL text says what is wrong), or turn the repo's dispatch row off with a reason. The first tick that passes clears this."
        ;;
    esac
  done < <(KIPI_DISPATCH_REFUSALS="$REFUSALS_FILE" python3 "$REFUSALS_PY" refused "$name" "${checks[@]}" 2>>"$LOG")
  return 0
}

# usage-pacer.py writes .kipi-no-dispatch with this first line. It is a plan-usage
# pause, not the founder's kill switch: it may stop only work whose routed build
# has a Claude link. Every other switch, whatever it says, keeps stopping
# everything (ASK-7394).
PACER_MARK="PACER usage pause"
pacer_pause_file() {  # pacer_pause_file <repo> -> 0 when the switch is the pacer's
  local f="$1/.kipi-no-dispatch" first
  [ -f "$f" ] || return 1
  IFS= read -r first < "$f" || true
  case "$first" in
    "$PACER_MARK"*) return 0 ;;
    *) return 1 ;;
  esac
}

# -> 0 when every line of the worker's routed build is off Claude. Read once per
# tick, and only when a pacer switch exists, so the healthy path pays nothing.
# A missing or unreadable route is not permission: the pause stands.
PACER_ROUTE_READ=""
PACER_ROUTE_OFF_CLAUDE=1
pacer_route_off_claude() {
  if [ -z "$PACER_ROUTE_READ" ]; then
    PACER_ROUTE_READ=1
    local route routes
    routes="$(python3 "$REPO/q-system/.q-system/scripts/model_route.py" pick --job worker 2>/dev/null)"
    if [ -n "$routes" ]; then
      PACER_ROUTE_OFF_CLAUDE=0
      while IFS= read -r route; do
        case "$route" in
          bedrock:*|codex:*) ;;
          *) PACER_ROUTE_OFF_CLAUDE=1; break ;;
        esac
      done <<PACER_ROUTE_EOF
$routes
PACER_ROUTE_EOF
    fi
  fi
  return "$PACER_ROUTE_OFF_CLAUDE"
}

# --- EMPTY-REPO MEMORY:BEGIN (ASK-7444) --------------------------------------
# A repo whose dry pick found 0 ready issues is left out of the rotation for an
# hour. Measured 2026-12-20 to 12-21: 292 of 607 passes in 24 h ended "nothing
# ready", 239 of them in six repos with no open tickets, about 30 s each, so they
# made the tick longer and the 900 s wait after it pushed every next tick later.
#
# THE SOURCE IS THIS SCRIPT'S OWN LAST ANSWER, NOT A NEW QUERY. No write-free
# per-repo ready count exists: `kipi work --ready-json` runs the brake, the fetch
# and the base resolution (linear-worker.sh:362-380), and the plain dry pick's
# out-of-repo line names Linear projects, not repos, so mapping it back would copy
# the worker's route_of into a second place. A 0 from the dry pick this script
# already runs costs nothing extra and means the same thing the pass would find.
#
# AFTER THE HOUR IT IS ASKED LAST, NOT FIRST (ASK-7444). A repo with no live run goes before a
# busy one, so each hour the empty repos were asked ahead of kipi-system. Measured 2026-12-24,
# 4:04 to 10:12 AM PT: 44 turns in six empty repos and 16 in one whose only ticket was held,
# 51 minutes in all. So an empty repo is offered only when no other repo has something left to
# start, and it has its old place again once its answer is 4 hours old. The cost: while another
# repo has work, a first ticket in an empty repo waits up to 4 hours, and so does a red PR there.
#
# A COUNT ABOVE 0 IS REMEMBERED FOR 15 MINUTES ONLY: "nothing ready (3 ready issue)" is a hold
# that can lift any minute, so an hour would starve the busiest repo. A repo that starts
# something is forgotten at once.
#
# One writer (empty_repo_note, at the "nothing ready" exit), one reader (pick_list).
EMPTY_REPOS_FILE="${KIPI_DISPATCH_EMPTY_FILE:-$HOME/.config/kipi/dispatch-empty-repos.tsv}"
EMPTY_REPO_TTL_S="${KIPI_DISPATCH_EMPTY_TTL_S:-3600}"
EMPTY_REPO_LATE_S="${KIPI_DISPATCH_EMPTY_LATE_S:-14400}"
HELD_REPO_TTL_S="${KIPI_DISPATCH_HELD_TTL_S:-900}"
repo_memory() {  # repo_memory <name>: skip (asked not long ago), late (asked last), or nothing
  local now at count age
  now="${KIPI_DISPATCH_NOW:-$(date +%s)}"
  # A row from before the count was written has two fields, and it was always a 0.
  IFS=' ' read -r at count <<<"$(awk -F'\t' -v n="$1" '$1 == n { t = $2; c = ($3 == "" ? 0 : $3) } END { print t, c }' "$EMPTY_REPOS_FILE" 2>/dev/null)"
  case "$at" in ''|*[!0-9]*) return 0 ;; esac
  age=$((now - at))
  if [ "$count" != "0" ]; then
    [ "$age" -ge "$HELD_REPO_TTL_S" ] || echo skip
  elif [ "$age" -lt "$EMPTY_REPO_TTL_S" ]; then echo skip
  elif [ "$age" -lt "$EMPTY_REPO_LATE_S" ]; then echo late
  fi
}
repo_left_to_ask() {  # repo_left_to_ask <names...> -> 0 when one of them may still start something this tick
  local name
  for name in "$@"; do
    [ "${CAPACITY_LANE:-0}" = "1" ] || return 0
    # A repo that had its turn in this round comes again in the next one: it is not done.
    case " ${KIPI_DISPATCH_LANE_TURN_REPOS:-} " in *" $name "*) return 0 ;; esac
    case " ${KIPI_DISPATCH_LANE_SKIP_REPOS:-} " in *" $name "*) ;; *) return 0 ;; esac
  done
  return 1
}
empty_repo_note() {  # empty_repo_note <name> <ready count>: remember it; no count forgets the repo
  local now tmp
  now="${KIPI_DISPATCH_NOW:-$(date +%s)}"
  tmp="$EMPTY_REPOS_FILE.$$"
  mkdir -p "$(dirname "$EMPTY_REPOS_FILE")" 2>/dev/null || true
  # `if`, not `[ ] && printf`: as the group's last command a false test made the
  # group fail, the mv never ran, and a repo that got tickets stayed skipped.
  { awk -F'\t' -v n="$1" '$1 != n' "$EMPTY_REPOS_FILE" 2>/dev/null
    if [ -n "$2" ]; then printf '%s\t%s\t%s\n' "$1" "$now" "$2"; fi
  } > "$tmp" 2>/dev/null && mv -f "$tmp" "$EMPTY_REPOS_FILE" 2>/dev/null \
    || { rm -f "$tmp" 2>/dev/null; say "empty-repo memory: could not write $EMPTY_REPOS_FILE; $1 will be asked again next pass"; }
  return 0
}
# A 0 COUNTED WITH THIS REPO'S OWN TICKETS LEFT OUT IS NOT "EMPTY" (PR #1361 r1,
# major). The worker drops KIPI_PICK_EXCLUDE ids before it counts, so a capacity
# pass (its repo's live runs excluded) or a pass with a branch hold in this repo
# can read 0 while the repo has ready work; measured 2026-12-18 to 12-21, 9 such
# 0s were followed by a dispatch in the same repo inside the hour. So the memory is
# written only when every excluded id is PLACED in another repo: by its branch-hold
# row or by its row in the live-run ledger, the two files the exclusion is built
# from. An id this cannot place, or a hold row with no repo, counts as this repo's:
# the safe direction is asking again.
#
# CAPACITY PASSES COUNT TOO, BY THE SAME TEST (ASK-7444 follow-up). The first cut
# refused every capacity pass. Live tick 2026-12-21 22:18Z: the rotation, shorter
# by the skipped repos, never reached two client repos, so capacity passes
# entered them, answered 0, and could never remember it; they would be asked every
# tick. Their exclusion was two runs live in other repos, which the ledger places.
empty_repo_count_is_whole() {  # empty_repo_count_is_whole <target path> <excluded ids...>
  local target="$1" id where
  shift
  for id in "$@"; do
    where="$( { awk -F'\t' -v i="$id" '$1 == i { print ($3 == "" ? "?" : $3) }' "${BRANCH_REFUSED_FILE:-/dev/null}"
                awk -F'\t' -v i="$id" '$2 == i { print ($3 == "" ? "?" : $3) }' "${LIVE_LEDGER:-/dev/null}"; } 2>/dev/null)"
    [ -n "$where" ] || return 1
    printf '%s\n' "$where" | grep -qxF -e "$target" -e '?' && return 1
  done
  return 0
}
# --- EMPTY-REPO MEMORY:END ---

# The rotation with every refused repo removed. Emits `name<TAB>path`.
#
# A REFUSED REPO IS SKIPPED, NOT A WALL. It drops out of the list and the rotation
# carries on past it; a repo that is permanently unsafe must not stall the repos
# behind it forever.
# pick_list [late]: the repos to ask, or with `late` only those that are asked last.
pick_list() {
  local name path remote out memory empty="" listed="" late=""
  while IFS=$'\t' read -r name path remote; do
    [ -n "$name" ] || continue
    # Before the preflight on purpose: the preflight is part of what a known-empty
    # repo costs (EMPTY-REPO MEMORY above).
    memory="$(repo_memory "$name")"
    if [ "$memory" = "skip" ]; then
      empty="${empty:+$empty }$name"
      continue
    fi
    [ "$memory" != "late" ] || late="${late:+$late }$name"
    [ "$memory" = "${1:-}" ] || continue
    if [ "$path" = "$REPO" ]; then
      # The home repo skips repo-preflight (it is the checkout this runs from), but
      # NOT the kill switch. SCAR (ASK-5803): usage-pacer.py writes .kipi-no-dispatch
      # into this pinned checkout first, its page said "paused in 7 repo(s)", and
      # this branch kept picking kipi-system tickets because only preflight read
      # the file. Same file, same meaning as repo-preflight.sh check kill-switch;
      # no refusal_note, a switch is a decision and not a fault to page on.
      #
      # ASK-7394: the pacer's own marker is the exception. It is not a human's
      # decision, and a build routed to Bedrock does not spend the plan it guards.
      if [ -f "$path/.kipi-no-dispatch" ]; then
        if pacer_pause_file "$path" && pacer_route_off_claude; then
          say "home repo $name ($path) has the pacer's usage pause, but the routed build is off Claude; entering it"
        else
          say "home repo $name ($path) is paused by .kipi-no-dispatch; not entering it -- $(head -c 200 "$path/.kipi-no-dispatch" 2>/dev/null | tr '\n' ' ')"
          continue
        fi
      fi
      printf '%s\t%s\n' "$name" "$path"
      listed="${listed:+$listed }$name"
      continue
    fi
    # A pacer pause on a target repo is decided here, not in preflight: preflight
    # runs every other check, and this is the one that depends on the model route.
    if pacer_pause_file "$path"; then
      if pacer_route_off_claude; then
        say "$name ($path) has the pacer's usage pause, but the routed build is off Claude; entering it"
      else
        say "$name ($path) is paused by the pacer's usage pause; the routed build bills Claude, not entering it"
        continue
      fi
    fi
    # STDOUT IS CAPTURED, NOT DISCARDED (ASK-741). This used to be
    # `>/dev/null 2>&1`, so the preflight named every failed check on stdout and
    # the dispatcher threw all of it away, logging only "REFUSED". A founder
    # reading that line cannot tell a client-repo refusal from an expired token
    # from an empty queue -- and "silent refusal is indistinguishable from nothing
    # to do" is the exact failure this issue exists to remove. The reason the gate
    # gives is the only thing that makes the gate legible.
    if out="$(bash "$PREFLIGHT" "$path" "$remote" 2>&1)"; then
      printf '%s\t%s\n' "$name" "$path"
      listed="${listed:+$listed }$name"
      refusal_note "$name" "$path" "" >/dev/null
    else
      say "preflight REFUSED $name ($path); not entering it -- $(printf '%s' "$out" | grep '^FAIL' | tr '\n' ';' | sed 's/;$//')"
      refusal_note "$name" "$path" "${out:-FAIL unnamed: preflight exited non-zero with no output}" >/dev/null
    fi
  done < <(rotation)
  [ "${1:-}" != "late" ] || return 0
  [ -z "$empty" ] || say "skip $empty: nothing to start at the last pass (0 ready inside ${EMPTY_REPO_TTL_S}s, or held inside ${HELD_REPO_TTL_S}s), not asked this pass (ASK-7444)"
  # shellcheck disable=SC2086  # a space-joined list of registry names
  if [ -n "$late" ] && repo_left_to_ask $listed; then
    say "asked last: $late, 0 ready at the last pass and another repo has something left to start (ASK-7444)"
  elif [ -n "$late" ]; then
    pick_list late
  fi
  # The counted "REFUSED as client engagement repos" line that used to follow is
  # gone with the refusal it counted (RULE-2026-10-30-A). A client repo that fails
  # a remaining check is named by the REFUSED line above, like any other repo.
  return 0
}

# --- LIVENESS BEACON: page when the heartbeat COMES BACK ------------------
# Founder ask 2026-07-28: "I want to get a slack notification that the heartbeat
# restarted when it does."
#
# The signal is the TRANSITION (was gone -> is back), never the level. This runs
# every 900s, so paging per tick would be 96 pings a day -- the cry-wolf failure
# that trains someone to mute the channel and costs the real alerts their job.
#
# Placed BEFORE every early exit on purpose. Most ticks legitimately skip (cap
# reached, nothing ready), and a skip is still proof of life. Recording the beat
# only on a dispatch would make a healthy-but-idle loop look dead, and would fire
# a false "resumed" ping on the next dispatch.
#
# A gap larger than GAP_MINUTES means it was not running: reboot, a manual
# unload/load, a crash the launchd watchdog restarted, or the Mac asleep. All
# four are worth one line.
GAP_MINUTES="${KIPI_DISPATCH_GAP_MINUTES:-45}"   # 3 missed ticks at 900s
BEAT_FILE="$HOME/.config/kipi/dispatch-lastbeat"
NOW_EPOCH="$(date -u +%s)"
LAST_BEAT="$(cat "$BEAT_FILE" 2>/dev/null || echo "")"
case "$LAST_BEAT" in ''|*[!0-9]*) LAST_BEAT="" ;; esac

if [ -z "$LAST_BEAT" ]; then
  say "heartbeat: first beat on record"
  page "kipi heartbeat: STARTED. The Linear loop is live and will check for ready issues every 15 min (no daily issue cap; live concurrency and the usage stop bound it). Nothing to do."
else
  GAP=$(( (NOW_EPOCH - LAST_BEAT) / 60 ))
  if [ "$GAP" -ge "$GAP_MINUTES" ]; then
    say "heartbeat: RESUMED after ${GAP}m without a beat"
    page "kipi heartbeat: RESUMED after ${GAP} min down (reboot, sleep, or a reload). The Linear loop is running again. Nothing to do -- this is the all-clear, not a fault."
  fi
fi
printf '%s' "$NOW_EPOCH" > "$BEAT_FILE"

LIVE="$(live_converges)"; LIVE="${LIVE:-0}"

# --- DAILY BUDGET (loop-exits.md exit 3) ---------------------------------
# The lane count bounds how many run AT ONCE. It does NOT bound how many
# run IN A DAY -- at ~1 issue/hour that is ~24 issues and ~144 `claude -p`
# sessions overnight, against a subscription with a real weekly ceiling.
# Measured 2026-07-28: one interactive night spawned 89 sessions and 44 reviewer
# runs. An unbounded heartbeat is a runaway-bill loop, which is exactly the
# thing loop-exits.md says an autonomous loop must not be.
#
# One issue costs up to MAX_ROUNDS x (1 agent + 1 reviewer) sessions. Do NOT read
# that as a fixed 6: the code default is 3 rounds, but the LOADED plist sets
# KIPI_DISPATCH_ROUNDS=4, so the live cost is up to 8 sessions per issue. The
# older comment here hardcoded 6 and quietly understated the running job by a
# third. Compute it from MAX_ROUNDS, never from a remembered number.
#
# THIS IS NOT A MONEY DIAL (founder correction, 2026-07-29). It caps SESSIONS and
# BLAST RADIUS, not dollars: how many issues per day may enter a loop that merges
# its own PRs. Two ceilings now sit behind it, not one -- since ASK-221 each review
# round is a real codex run, so an issue also spends up to MAX_ROUNDS of a
# separate external quota that did not exist when this number was chosen.
#
# LIFTED 2026-11-08 (D28, ASK-4003). Founder, verbatim: "We need to get the work
# done so we need to consider taking the three cap off unless it's the
# tremendmental. Unless there's a really good reason to keep the cap, we should
# take it off so we can get this work done". The plist carries 96, one per tick,
# so no daily cap is in effect. And no usage stop line either (D31): "This
# account's usage resets 2:00 p.m. on Tuesday so there isn't a reason to stop at
# all."
#
# THE 2026-07-30 REASONS FOR HOLDING AT 3, RE-CHECKED THAT DAY:
#   1. Per-issue cost: what bounds it is the weekly limit itself. The worker
#      halts on the limit line (env-failure-lib.sh reads "hit your weekly limit"
#      as environmental) rather than burning attempts. NOT the usage breaker: it
#      meters only bots that write usage-ledger rows, and the worker writes none
#      (PR #653 round 1, ASK-3126).
#   2. No accepted-change signal: a merge needs validate, verify and
#      kipi/reviewer-approved, and the round cap holds per issue.
#   3. Review rounds are load-bearing: unchanged, enforced per issue.
#   4. The evidence gaps (sp-48688b24, sp-1d1ad606) were fixed long ago.
# Still bounding the loop: live concurrency, one run per repo and the lanes free;
# no count of open PRs (RULE-2026-12-23-NOPRCOUNT). Until then it also named the ceiling of
# 5 and the tick. Lower the cap only on measured evidence.
#
# THE 96 IS GONE TOO (ASK-7528, 2026-12-20). D28 lifted the cap by setting the
# number to 96, one per 15-minute tick, which could never bind. Parallel and
# capacity lanes (RULE-2026-12-15-PARALLEL) now dispatch more than one issue per
# tick, and at 23:31Z the log read "DAILY CAP: 96/96 ... stopping until 7:00
# local" with tickets still queued: a lifted cap had come back as a number. So the
# production lane has NO number. DAILY_MAX stays empty and KIPI_DISPATCH_DAILY_MAX
# is not read, so an installed plist that still carries 96 cannot re-cap it. The
# counter file stays (the urgent slot and the budget= log field use it). Only the
# test lane keeps a cap, KIPI_DISPATCH_TEST_MAX below.
DAILY_MAX=""
# The budget day starts at RESET_HOUR LOCAL, not at midnight and not at UTC.
# Founder-set 2026-07-28, and the reasoning is safety, not tidiness:
#
#   UTC midnight     rolls at 17:00 local -- refills at teatime, leaving the loop
#                    idle through the whole working day it was meant to serve.
#   local midnight   refills the instant the founder falls asleep, handing a full
#                    budget to an unattended overnight run. Worst of the three.
#   local 07:00      overnight can only spend what is LEFT from yesterday, and a
#                    fresh budget arrives when someone is awake to watch it.
#
# Implemented by shifting the clock back RESET_HOUR hours and taking that date,
# so 03:00 Tuesday still belongs to Monday's budget. The file NAME carries the
# label, so the rollover needs no timer, no cron entry and no state machine: a
# new budget day is simply a new filename that reads 0.
RESET_HOUR="${KIPI_DISPATCH_RESET_HOUR:-7}"
# BSD date (macOS) uses -v; GNU date uses -d. Try both so this is not silently
# wrong on a Linux box, where a failed shift would fall back to today's date and
# quietly restore the midnight behaviour.
BUDGET_DAY="$(date -v-"${RESET_HOUR}"H +%Y-%m-%d 2>/dev/null \
              || date -d "-${RESET_HOUR} hours" +%Y-%m-%d 2>/dev/null)"
if [ -z "$BUDGET_DAY" ]; then
  say "FATAL: could not compute the budget day (neither BSD nor GNU date worked)"
  page_once budget-day "kipi dispatch: cannot compute its spend budget window, so it refused to dispatch rather than run uncapped. Do: check \`date -v-7H\` on this machine."
  exit 1
fi
page_clear budget-day
# --- TWO LANES: production and verification -------------------------------
# Founder directive 2026-07-30: "refill the budget for this test -- the budget
# should never stop testing."
#
# The principle, and why a counter reset was the WRONG answer. The cap protects
# production dispatch: sessions, blast radius, an unattended loop that merges its
# own PRs. It was never meant to stop us PROVING the loop works. On 2026-07-30 it
# did exactly that: the day's three slots went to runs that opened no PR, so the
# dispatcher-driven proof could not be attempted at all until 07:00 the next day.
# A gate that blocks verification is not protecting anything.
#
# Resetting the counter would have conflated a test run with a production run and
# put the same wall back tomorrow. So verification gets its OWN budget: its own
# counter file, its own cap, and a visible label in every line it writes. The
# production budget keeps its own counter too; its cap was lifted to 96 on
# 2026-11-08 (D28, see above DAILY_MAX), and the test lane keeps its own. The production number is gone entirely (ASK-7528).
#
# A SEPARATE CAP, NOT NO CAP. "Never stop testing" is not "never bounded": an
# unbounded test lane is the same runaway loop wearing a different label, and the
# codex spend is just as real. Two slots, resetting on the same budget day, is
# enough to run a proof and retry it once.
DISPATCH_LANE="${KIPI_DISPATCH_LANE:-production}"
case "$DISPATCH_LANE" in
  production) COUNT_SUFFIX=""      ; LANE_MAX="$DAILY_MAX" ; LANE_TAG="" ;;
  test)       COUNT_SUFFIX="-test" ; LANE_MAX="${KIPI_DISPATCH_TEST_MAX:-2}" ; LANE_TAG="[test] " ;;
  *) say "FATAL: unknown KIPI_DISPATCH_LANE '$DISPATCH_LANE' (expected production|test)"; exit 1 ;;
esac
# The lane is named in the log on every non-production run, so a test dispatch can
# never be mistaken for the unattended proof later. The proof is a verdict record
# carrying invoker=worker; a lane label in the log is how a human tells which run
# produced it.
[ "$DISPATCH_LANE" = "production" ] || say "${LANE_TAG}lane=$DISPATCH_LANE cap=$LANE_MAX (production budget untouched)"
DAILY_MAX="$LANE_MAX"
COUNT_FILE="$HOME/.config/kipi/dispatch-count$COUNT_SUFFIX-$BUDGET_DAY"
DISPATCHED_TODAY="$(cat "$COUNT_FILE" 2>/dev/null || echo 0)"
case "$DISPATCHED_TODAY" in ''|*[!0-9]*) DISPATCHED_TODAY=0 ;; esac

# Empty DAILY_MAX is the production lane: no cap (ASK-7528). Only the test lane has one.
if [ -n "$DAILY_MAX" ] && [ "$DISPATCHED_TODAY" -ge "$DAILY_MAX" ]; then
  # Say it once per day, not every 15 minutes -- a budget ceiling repeated 96
  # times is the cry-wolf failure, and this is not an error state anyway.
  # NO PAGE (ASK-7444): page() files a Linear ticket for Sana, and this one said
  # "Do: nothing". A ticket no builder can act on is refused by the founder ruling of
  # 2026-12-21, so the cap says it in the log once and files nothing. The cap stays
  # for the TEST lane only: it does no fleet work (last used 2026-07-30), holds no
  # live ticket, and is the control test-dispatch-no-daily-cap.sh case 3 fires.
  if [ ! -f "$COUNT_FILE.paged" ]; then
    say "${LANE_TAG}DAILY CAP: $DISPATCHED_TODAY/$DAILY_MAX issues dispatched for budget day $BUDGET_DAY (lane=$DISPATCH_LANE), stopping until ${RESET_HOUR}:00 local"
    : > "$COUNT_FILE.paged"
  fi
  exit 0
fi

# --- API-CREDIT BUDGET GATE (ASK-4311; no daily allowance since ASK-4761) ---
# THE DOLLAR CEILING, beside the issue-count ceiling above. The fleet bills the
# founder's Console API credits instead of his plan, and his constraint is "I
# dont want to pay more myself". Each key's credit and billing cycle come from
# ~/.config/kipi/fleet-api.json. There is no per-day share: the key probe below
# is the only stop, and it reads a key unusable once its credit left reaches
# the reserve_usd floor. The plan-billing file is read in one place, the
# paused branch, so API credit is always spent before the plan.
#
# A READER, DELIBERATELY. `probe` only reads. Neither consumes the
# paused fleet's one daily re-probe, which a 15-minute tick would otherwise burn
# before any run could use it.
#
# THE GATE PASSES ONLY ON AN ANSWER IT UNDERSTANDS (PR #717 review round 3,
# major). It used to promise "fail open" and then sent any nonzero probe, a
# Python crash included, into the paused branch, which stopped the tick AND
# paged "both credits read as exhausted ... Do: nothing". The promise was the
# wrong half to keep: every fleet run goes through this same helper, so a crash
# here is a crash in every run, and launching them burns each issue's attempts
# for nothing. So a crash now stops the tick too, but under its OWN page that
# names the exit code and the helper's last stderr line. Four answers, four
# pages, and each branch clears the others' markers so a flip between
# conditions cannot leave a stale marker that silences the next page.
# A MISSING helper file is not a crash: it means this checkout predates the
# fleet door, its worker still bills the plan, and there is nothing to gate.
KEY_HELPER="$REPO/q-system/.q-system/scripts/fleet_api_key.py"
api_gate_page() {   # api_gate_page <marker> <text>: page one condition, clear the rest
  local k
  for k in api-keys-missing api-keys-paused api-helper-broken api-budget; do
    [ "$k" = "$1" ] || page_clear "$k"
  done
  page_once "$1" "$2"
}
# PLAN-BILLING OVERRIDE (ASK-4714). The founder ruled 2026-11-12 that the
# worker may run on the Claude plan while the API credit cannot pay, and
# 2026-12-04: "when we have API credits we should use the API credits", the
# plan only "if I say we do". A bare KIPI_FLEET_API_KEYS=0 has no expiry and
# launchd never had it, so the ruling lives in a dated file instead. It is read
# in ONE place: every key exhausted (4:paused). ASK-6443 also read it on a spent
# day; ASK-4761 removed the daily allowance, so a key with credit is never
# overridden. The plan's own weekly stop is usage-pacer.py cap_pct, which gates
# only while this file holds. Any bad or lapsed file returns 1 and the caller
# stops the tick. The file's date is a UTC date and holds until UTC midnight
# before it.
plan_billing_active() {   # -> 0 and sets PB_FILE / PB_UNTIL when the file holds
  PB_FILE="${KIPI_FLEET_PLAN_BILLING_FILE:-$HOME/.config/kipi/fleet-plan-billing-until}"
  PB_UNTIL="$(head -n 1 "$PB_FILE" 2>/dev/null | tr -d '[:space:]')"
  # Round-trip the date: a shape match alone lets 2026-13-45 through.
  local ok
  ok="$(date -u -d "$PB_UNTIL" +%Y-%m-%d 2>/dev/null || date -u -j -f %Y-%m-%d "$PB_UNTIL" +%Y-%m-%d 2>/dev/null)"
  [ -n "$PB_UNTIL" ] && [ "$ok" = "$PB_UNTIL" ] && [[ "$(date -u +%Y-%m-%d)" < "$PB_UNTIL" ]]
}
if [ "${KIPI_FLEET_API_KEYS:-1}" != "0" ] && [ -f "$KEY_HELPER" ]; then
  API_ERR="$(mktemp "${TMPDIR:-/tmp}/kipi-api-gate.XXXXXX" 2>/dev/null || echo /dev/null)"
  KEY_RC=0
  KEY_LINE="$(python3 "$KEY_HELPER" probe 2>"$API_ERR")" || KEY_RC=$?
  KEY_ERR="$(tail -n 1 "$API_ERR" 2>/dev/null)"
  # NO DAILY ALLOWANCE (ASK-4761, RULE-2026-12-04-B). The `budget` gate that
  # stopped each tick at (credit left / days left in the cycle) is gone. Founder,
  # 2026-12-04, verbatim: "get through as many as you can and finish them
  # completely until you run out of API credits." What stops the fleet now is the
  # key probe above: a key is usable only while its credit left is over the
  # founder's reserve_usd floor (fleet_api_key._usable), so the prepaid credit
  # is the ceiling and the purchased balance is never reached.
  [ "$API_ERR" = "/dev/null" ] || rm -- "$API_ERR" 2>/dev/null || true
  case "$KEY_RC:$KEY_LINE" in
    "4:no key"*)
      say "API KEYS: $KEY_LINE -- nothing can run until that is fixed"
      api_gate_page api-keys-missing "kipi dispatch: the fleet has no usable API key ($KEY_LINE), so no run starts. Every run would exit 4 with no spend row. Do: what the line names. A missing Keychain item: add service kipi-fleet-api-key-<slot>. An unknown credit or cycle: set monthly_credit_usd and current_cycle_expires_utc in ~/.config/kipi/fleet-api.json. Auto-reload not confirmed off: auto_reload_off_confirmed_at, set only once it is. The next tick starts on its own."
      exit 0 ;;
    "4:paused")
      if plan_billing_active; then
        say "API KEYS: PLAN BILLING OVERRIDE: every key reads exhausted, so runs bill the PLAN, not the API credit, until $PB_UNTIL (file $PB_FILE); KIPI_FLEET_API_KEYS=0 for this tick's worker runs"
        export KIPI_FLEET_API_KEYS=0
        # The budget branch used to clear these; with it gone (ASK-4761) the
        # override clears them itself, so a stale paused page cannot linger.
        for k in api-keys-missing api-keys-paused api-helper-broken api-budget; do page_clear "$k"; done
      else
      say "API KEYS: every known key's credit read as exhausted; paused until the next budget day re-probes"
      api_gate_page api-keys-paused "kipi dispatch: every known API key's credit read as exhausted, so the fleet is paused. It re-probes once at the start of the next budget day and the first success resumes it. Nothing buys credit. Do: nothing, or check \`fleet_api_key.py status\`."
      exit 0
      fi ;;
    0:*)
      for k in api-keys-missing api-keys-paused api-helper-broken api-budget; do page_clear "$k"; done ;;
    *)
      say "API KEYS: the key helper answered nothing the gate understands (probe rc=$KEY_RC, '${KEY_LINE}', stderr '${KEY_ERR}'); stopping the tick"
      api_gate_page api-helper-broken "kipi dispatch: fleet_api_key.py is broken (probe rc=$KEY_RC, last stderr line: ${KEY_ERR:-none}), so no run starts. Every fleet run goes through the same helper and would fail the same way. This is NOT a spent credit. Do: run python3 $KEY_HELPER probe in $REPO and fix what it prints."
      exit 0 ;;
  esac
fi

# The cause, when it is memory (ASK-7790; the memory stop and the disk floor both print it): on 2026-12-21 the floor was swap, not
# worktrees. memory_cause.py is the one wording the reaper and janitor share.
MEMORY_CAUSE_PY="$REPO/q-system/.q-system/scripts/memory_cause.py"
memory_cause() { python3 "$MEMORY_CAUSE_PY" </dev/null 2>/dev/null || echo "swap: could not read"; }
# The runs this tick already started, from kipi-dispatch-pinned.sh. capacity_lanes_free
# below subtracts the ones the disk reading cannot show yet, and only those.
# THE MEMORY GATE THAT STOOD HERE IS GONE (RULE-2026-12-23-MEMISDISK, ASK-7444). It held at
# "free memory under 20 percent" or 14 claude processes. An agent set both after the swap
# event of 2026-11-08. It took 5 points for every run of the tick, also the finished ones:
# in 52 of 53 holds since 2026-12-20 the real reading was 29 to 55 percent. Memory is still
# a stop: linear-lanes.sh counts what new runs may push into swap as disk.
RESERVED_RUNS="${KIPI_DISPATCH_RESERVED_RUNS:-0}"
case "$RESERVED_RUNS" in ''|*[!0-9]*) RESERVED_RUNS=0 ;; esac

# gh is what every downstream step needs; failing here with a clear page beats
# dispatching an agent that dies opening its PR.
#
# LOOK FOR IT BEFORE PAGING ABOUT IT. launchd hands a job the bare
# /usr/bin:/bin:/usr/sbin:/sbin, so a gh installed by homebrew is not "missing", it
# is one directory off a minimal PATH -- and "fix PATH in the plist" is a search
# this script can perform itself. Prepending a directory to this process's own PATH
# is scoped to this run and touches nothing on disk, so there is no state to undo.
if ! command -v gh >/dev/null 2>&1; then
  for _ghdir in /opt/homebrew/bin /usr/local/bin "$HOME/.local/bin"; do
    if [ -x "$_ghdir/gh" ]; then
      PATH="$_ghdir:$PATH"; export PATH
      say "self-heal: gh was not on the launchd PATH; found $_ghdir/gh and prepended $_ghdir for this run"
      break
    fi
  done
fi
if command -v gh >/dev/null 2>&1; then
  page_clear gh-missing
fi
if ! command -v gh >/dev/null 2>&1; then
  say "FATAL: gh not on PATH ($PATH)"
  page_once gh-missing "kipi dispatch: gh CLI is not on PATH and I could not find it in the usual install dirs, so no PR can be opened and the Linear loop is stalled. Do: install gh, or add its directory to PATH in com.kipi.dispatch.plist."
  exit 1
fi

# --- DISK FLOOR (ASK-3648) ----------------------------------------------
# A tick can cut up to three worktrees (worker tree, review tree, the reviewer's
# own copy) and start sessions whose swap lands on the same disk. On 2026-11-08
# the disk reached 0 bytes free: every write on the Mac failed, this log
# included. The PreToolUse floor (worktree-disk-floor.py) never fired, because
# no tree in that run was cut by a tool call. The worker and reviewer cut them
# from shell, and this dispatcher is what starts both, so the floor is held here.
#
# Under the floor: run the worktree reaper once (it removes only clean, idle
# trees, never with --force), measure again, and if still under, dispatch
# nothing. No ticket is claimed, counted or set aside, because a full disk is not
# the ticket's fault. The next heartbeat (15 min) measures again and resumes by
# itself. NO TICKET AND NO PAGE (founder ruling 2026-12-21, ASK-7790: "Never
# open a ticket on that stop"). On 2026-12-21 the low disk was macOS swap (17 GB
# of swapfiles in /System/Volumes/VM), which no ticket builder can free, so the
# page_once disk-floor ticket (ASK-7850) had no action. The DISK FLOOR line below
# and the reaper run are the record and the automated action.
# On a broken measurement (exit 2) the tick proceeds: `git worktree add` fails
# loudly on a full disk anyway, and refusing on a bad reading would hold every
# tick with nothing that clears it.
DISK_FLOOR_PY="$REPO/q-system/.q-system/scripts/worktree-disk-floor.py"
WORKTREE_REAPER="${KIPI_WORKTREE_REAPER:-$REPO/q-system/.q-system/scripts/worktree-reaper.py}"
disk_floor_check() {
  [ -f "$DISK_FLOOR_PY" ] || { echo "disk-floor: $DISK_FLOOR_PY missing"; return 2; }
  python3 "$DISK_FLOOR_PY" --check </dev/null 2>>"$LOG"
}
FLOOR_LINE="$(disk_floor_check)"; FLOOR_RC=$?
if [ "$FLOOR_RC" -eq 1 ]; then
  say "disk floor: $FLOOR_LINE; running the worktree reaper once before deciding"
  python3 "$WORKTREE_REAPER" --apply </dev/null >>"$LOG" 2>&1 || true
  FLOOR_LINE="$(disk_floor_check)"; FLOOR_RC=$?
fi
if [ "$FLOOR_RC" -eq 1 ]; then
  say "DISK FLOOR: $FLOOR_LINE after the reaper ran; $(memory_cause). No dispatch this tick and no ticket touched; the next heartbeat measures again."
  exit 0
fi
[ "$FLOOR_RC" -eq 2 ] && say "disk floor: $FLOOR_LINE; proceeding (a full disk still fails git worktree add loudly)"

# --- WHICH REPO GETS THIS TURN -------------------------------------------
# pick_list() has already refused every candidate that failed its preflight, so
# nothing below has to re-check safety -- and nothing below is allowed to add a
# candidate back.
# --- CAPACITY-LANE:BEGIN (ASK-7444) -----------------------------------------
# Founder, 2026-12-19: work tickets concurrently "as long as the CPU doesn't get
# overly worked". Measured that day: 25 ready kipi-system tickets drained at one
# run per repo per tick, about 4 an hour, because the rotation fill only adds a
# run to a repo with nothing live. kipi-dispatch-pinned.sh now runs capacity
# passes after the rotation (KIPI_DISPATCH_CAPACITY_LANE=1). Each one starts at
# most one more run in a repo that already has one, and only while the machine
# has a lane left.
#
# THE LANE COUNT COMES FROM linear-lanes.sh --capacity, never a copy of its
# formula (disk floor, 0.4 GB a lane, and memory that may swap). A live run's worktree is already in the
# disk it reads, so subtracting $LIVE counted every run twice. The same goes for a
# run this tick started once its worktree is there (PR #1530 round 1, major: 3 such
# runs turned 1 free lane into -2). Only a run with no worktree yet is subtracted
# (never more than are live: one that ended at once holds nothing). One with a worktree goes to
# linear-lanes.sh by pid, which charges the memory it has not taken yet.
# An unreadable answer is 0. Why fail closed: a wrong 0 waits one tick, a wrong
# large number stacks runs on a machine already struggling (2026-11-08: about 16
# claude processes pushed swap to 10 GB and filled the disk).
#
# Everything else still holds on a capacity pass: the turn lock, preflight and .kipi-no-dispatch in pick_list, the
# parallel-lane gate (disjoint DoR Files) and the one-run-per-issue guards below.
LANES_SH="${KIPI_DISPATCH_LANES_SH:-$REPO/q-system/.q-system/scripts/linear-lanes.sh}"
CAPACITY_LANE="${KIPI_DISPATCH_CAPACITY_LANE:-0}"
capacity_lanes_free() {
  local cap pid issue seen=""
  local starting="${RESERVED_RUNS:-0}"
  for pid in ${KIPI_DISPATCH_RESERVED_PIDS:-}; do
    issue="$(awk -F'\t' -v p="$pid" '$1 == p {print tolower($2); exit}' "${LIVE_LEDGER:-/dev/null}" 2>/dev/null)"
    [ -n "$issue" ] && [ -e "${KIPI_DISPATCH_TREES:-$HOME/.config/kipi/worktrees}/$issue/.git" ] && starting=$((starting - 1)) && seen="$seen $pid"
  done
  [ "$starting" -ge 0 ] || starting=0
  [ "$starting" -le "${LIVE:-0}" ] || starting="${LIVE:-0}"
  cap="$(KIPI_LANE_STARTED_PIDS="$seen" bash "$LANES_SH" --capacity </dev/null 2>/dev/null | tail -1)"
  case "$cap" in ''|*[!0-9]*) cap=0 ;; esac
  printf '%s' "$((cap - starting))"
}
# 0 = this pass may go on. A rotation pass asks the same count: it is the memory stop
# (RULE-2026-12-23-MEMISDISK). It goes on when the disk could not be read (FLOOR_RC 2), as
# the DISK FLOOR block does: a hold there would have nothing that clears it.
# NO TICKET AND NO PAGE (RULE-2026-12-21-NOUNBUILDABLE): no builder frees memory. The line
# with its cause is the record, and the next tick reads again.
capacity_lane_gate() {
  if [ "${CAPACITY_LANE:-0}" != "1" ]; then
    [ "${FLOOR_RC:-0}" != "2" ] || return 0
    LANES_FREE="$(capacity_lanes_free)"
    [ "$LANES_FREE" -gt 0 ] && return 0
    say "memory gate: not filling a slot this tick (linear-lanes.sh --capacity minus the runs this tick started = $LANES_FREE: one more run could take the disk under its floor); $(memory_cause). No ticket and no page; the next tick reads again."
    return 1
  fi
  LANES_FREE="$(capacity_lanes_free)"
  if [ "$LANES_FREE" -gt 0 ]; then
    say "capacity lane: $LANES_FREE lane(s) free ($LIVE live), looking for a repo with another ready ticket"
    return 0
  fi
  say "capacity lane: no lane free ($LIVE live, linear-lanes.sh --capacity minus the runs this tick started = $LANES_FREE); no extra run this tick"
  return 1
}
# The pick's exclusion list. Every pass leaves out the issues this tick already
# dispatched or was refused on (KIPI_DISPATCH_LANE_SKIP_ISSUES), so a run that
# ended at once is not started again when the rotation cursor wraps back to its
# repo (ASK-7472). A capacity pass also adds every issue already live in the
# target repo, so its pick lands on a DIFFERENT ticket instead of the live one.
capacity_pick_exclude() {
  local base="$1" extra="${KIPI_DISPATCH_LANE_SKIP_ISSUES:-}"
  if [ "${CAPACITY_LANE:-0}" = "1" ]; then
    extra="$(live_issues_in "$TARGET_PATH" | tr ',' ' ') ${KIPI_DISPATCH_LANE_SKIP_ISSUES:-}"
  fi
  # shellcheck disable=SC2086  # word-split on purpose: one space-joined list
  echo $base $extra
}
# --- CAPACITY-LANE:END ---
# The markers are load-bearing: test-dispatch-capacity-lanes.sh cuts this block
# out and sources it, so it tests the shipped gate and not a copy.
capacity_lane_gate || exit 0

# Hold the turn across read-select-advance. A dispatcher that cannot get the lock
# is not an error: another one is mid-selection and will advance the cursor.
if ! turn_lock; then
  say "skip: another dispatcher holds the selection turn"
  exit 0
fi
PICKS="$(pick_list)"

# A dry pick list, for proving the gate from outside. It prints what selection
# WOULD choose and exits before any work is claimed or any agent starts. It runs
# AFTER the preflight filter on purpose: a dry run that listed the raw rotation
# would show a repo that the real path refuses, which is a report that lies in the
# safe-looking direction.
if [ "${KIPI_DISPATCH_PICK_DRY:-0}" = "1" ]; then
  printf '%s\n' "$PICKS"
  exit 0
fi

# FLEET POSTURE, STATED EVERY RUN (ASK-729). The HOLD line below only prints when
# a non-home repo actually wins a turn, and `dispatch.enabled` is true for 0 of the
# 23 registry rows -- so the rotation reaches nothing, the HOLD never fires, and
# the whole cross-repo gap has been invisible in this log since 2026-08-01. That
# silence is what let sp-09c61b20 stay the record for 13 days while the code had
# already moved past it.
#
# Both numbers, unconditionally, even when they are zero: "0 opted in" is the
# single most useful fact about why no client repo is being served, and a line
# that only appears when something happens cannot say it.
FLEET_TOTAL="$(python3 -c 'import json,sys
try: d=json.load(open(sys.argv[1]))
except Exception: sys.exit(0)
print(len(d.get("instances",[])))' "${KIPI_DISPATCH_REGISTRY:-$REPO/instance-registry.json}" 2>/dev/null)"
FLEET_OPTED="$(fleet_candidates 2>/dev/null | awk -F'\t' -v h="$REPO" 'NF && $2 != h' | wc -l | tr -d ' ')"
# NO "HELD" COUNT ANY MORE. This line was written while kipi-dispatch.sh:726 held
# every non-home target on unfinished cross-repo gh scoping, and it counted each
# such pick as held. ASK-738 (#146) scoped every gh call and DROPPED that hold, so
# the same number now describes repos the run ENTERS. Reporting them as held while
# entering them is worse than the silence this line replaced: a reader would take
# it as the reason nothing ran. Caught by the Codex review of #143 after the two
# branches merged; each was correct alone.
#
# The opted-in count survives because it is the useful half: "0 of 25 opted in" is
# still the single most useful fact about why no other repo is being served, and a
# line that only appears when something happens cannot say it.
say "dispatch: ${FLEET_OPTED:-0} of ${FLEET_TOTAL:-0} registered repo(s) opted in for cross-repo dispatch"

# --- BRANCH REFUSAL EXIT (ASK-3993, sp-c0c71ad1) ------------------------------
# A BRANCH REFUSAL COSTS ONE TICK, NOT EVERY TICK. branch_guard (ASK-358) refuses
# a dispatch whose issue has an open PR on a branch converge would not commit
# into. Before this block the refusal was `branch_guard || exit 0`, nothing in the
# loop changed its condition, and the next tick picked the same thing again. On
# 2026-11-08 from 15:02:43Z a stopped lane PR (#647, on sana/ask-3985-self-cap)
# was offered as reviewer rework every tick, and the whole queue waited behind it
# until a person closed the PR.
#
# THE EXIT IS TWO HALVES, BOTH ON THE TICK THAT REFUSES. A redrive that picked the
# PR spends that PR one attempt at this head through its own atomic ledger
# (mark-dispatched), so the selector stops offering it until the PR moves. And
# the issue is set aside here for a day, so the next fresh pick goes past it.
# After the day the guard re-tests it: a closed or renamed PR now passes, and a
# PR still on the wrong branch is set aside for another day. One refused tick a
# day, never a jam.
#
# NOTHING HERE TOUCHES THE PR OR ITS BRANCH. The lane that owns a branch owns its
# PR; the open-pr board state carries the PR own exits (wip_release, ASK-3962).
#
# Job state, never a tracked file (separate-worktrees.md). branch_refused_record
# writes new holds through a temp and a rename. branch_refused_active prunes a
# cleared hold the same way, so a later gh outage cannot resurrect it.
BRANCH_REFUSED_FILE="$HOME/.config/kipi/dispatch-branch-refused.tsv"
BRANCH_REFUSED_TTL_S=86400
branch_refused_active() {  # the held issues whose refusal still stands
  local now held prs rc active repo issues kept finishes frc cap_states tmp
  now="$(date +%s)"
  held="$(awk -F'\t' -v now="$now" -v ttl="$BRANCH_REFUSED_TTL_S" \
    'NF >= 2 && $2 ~ /^[0-9]+$/ && now - $2 < ttl { print $1 "\t" $3 }' \
    "$BRANCH_REFUSED_FILE" 2>/dev/null | sort -u)"

  # A FINISH TAKEN AFTER A REFUSAL ENDS THAT SET-ASIDE (ASK-7973). cap_states
  # records finish's own at in the ladder state. ASK-7226 was refused at 17:31,
  # took rung 4 finish at 17:57, and stayed unpickable for the rest of the day
  # because the old refusal was never revisited. One finish-times read per call.
  finishes=""; frc=0; cap_states=""
  if [ -n "${REPO:-}" ]; then
    cap_states="$REPO/q-system/.q-system/scripts/cap_states.py"
    if [ -f "$cap_states" ]; then
      finishes="$(python3 "$cap_states" finish-times 2>>"${LOG:-/dev/null}")"; frc=$?
    else
      cap_states=""
    fi
  fi
  if [ -n "$held" ] && [ -n "$finishes" ] && [ "$frc" -eq 0 ]; then
    tmp="$BRANCH_REFUSED_FILE.tmp.$$"
    FINISHES="$finishes" awk -F'\t' -v now="$now" -v ttl="$BRANCH_REFUSED_TTL_S" '
      BEGIN {
        times = ENVIRON["FINISHES"]
        n = split(times, rows, "\n")
        for (i = 1; i <= n; i++) {
          if (split(rows[i], f, "\t") < 2 || f[2] !~ /^[0-9]+$/) continue
          finish[f[1]] = f[2] + 0
        }
      }
      {
        live = NF >= 2 && $2 ~ /^[0-9]+$/ && now - $2 < ttl
        if (live && ($1 in finish) && finish[$1] > $2 + 0) next
        if (live) print
      }
    ' "$BRANCH_REFUSED_FILE" > "$tmp" 2>/dev/null
    if [ $? -eq 0 ] && mv -f "$tmp" "$BRANCH_REFUSED_FILE" 2>/dev/null; then
      held="$(awk -F'\t' '{ print $1 "\t" $3 }' "$BRANCH_REFUSED_FILE" 2>/dev/null | sort -u)"
    else
      rm -f "$tmp" 2>/dev/null || true
    fi
  fi
  [ -n "$held" ] || return 0

  # A hold names the repo whose open PRs can end it. The dispatcher cd's to the
  # home repo once and never leaves, so an unscoped `gh pr list` answers about
  # home for every hold, including one recorded in an opted-in client repo: an
  # empty home board then cleared that hold and the next tick refused it again.
  # One query per distinct repo, shared by every hold in that repo, never one
  # per issue. A row written before the repo column existed names no repo and
  # stays held until its TTL: the home board is not evidence about a client repo.
  active="$(printf '%s\n' "$held" | awk -F'\t' 'NF < 2 || $2 == "" { print $1 }')"
  while IFS= read -r repo; do
    [ -n "$repo" ] || continue
    issues="$(printf '%s\n' "$held" | awk -F'\t' -v r="$repo" 'NF >= 2 && $2 == r { print $1 }')"
    prs="$(cd "$repo" 2>/dev/null && gh pr list --state open --json number,headRefName,title,isCrossRepository --limit 100 2>/dev/null)"
    rc=$?
    if [ "$rc" -ne 0 ] || [ -z "${prs//[[:space:]]/}" ]; then
      active="$active
$issues"
      continue
    fi
    kept="$(PRS_JSON="$prs" python3 -c '
import json, os, re, sys
held = [line.strip() for line in sys.argv[1].splitlines() if line.strip()]
try:
    prs = json.loads(os.environ.get("PRS_JSON", ""))
except Exception:
    sys.exit(2)
if not isinstance(prs, list):
    sys.exit(2)
token = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2,6}-[0-9]+(?![0-9])")
mismatch = set()
for pr in prs:
    if not isinstance(pr, dict) or pr.get("isCrossRepository") is True:
        continue
    branch = pr.get("headRefName") or ""
    refs = {m.group(0).upper() for m in token.finditer(branch + "\n" + (pr.get("title") or ""))}
    for issue in refs:
        if branch != "sana/" + issue.lower():
            mismatch.add(issue)
print(" ".join(i for i in held if i.upper() in mismatch))
' "$issues")"
    rc=$?
    if [ "$rc" -ne 0 ]; then
      active="$active
$issues"
    else
      active="$active
$kept"
    fi
  done < <(printf '%s\n' "$held" | awk -F'\t' 'NF >= 2 && $2 != "" { print $2 }' | sort -u)

  active="$(printf '%s\n' "$active" | awk 'NF' | sort -u)"
  # Through the environment, split on blanks too: macOS awk refuses a newline in
  # -v, so with two holds this never pruned, and one repo's holds share a line.
  KEEP="$active" awk -F'\t' -v now="$now" -v ttl="$BRANCH_REFUSED_TTL_S" \
    'BEGIN { n = split(ENVIRON["KEEP"], k, /[ \n]+/); for (i = 1; i <= n; i++) if (k[i] != "") keep_set[k[i]] = 1 }
     NF >= 2 && $2 ~ /^[0-9]+$/ && now - $2 < ttl && ($1 in keep_set) { print }' \
    "$BRANCH_REFUSED_FILE" > "$BRANCH_REFUSED_FILE.tmp.$$" 2>/dev/null \
    && mv -f "$BRANCH_REFUSED_FILE.tmp.$$" "$BRANCH_REFUSED_FILE"
  printf '%s\n' "$active" | tr '\n' ' ' | sed 's/ *$//'
}
branch_refused_record() {  # branch_refused_record <issue> [repo-path]: the writer of new holds
  local now tmp repo
  now="$(date +%s)"; tmp="$BRANCH_REFUSED_FILE.tmp.$$"; repo="${2:-}"
  mkdir -p "$(dirname "$BRANCH_REFUSED_FILE")" 2>/dev/null || true
  { awk -F'\t' -v now="$now" -v ttl="$BRANCH_REFUSED_TTL_S" -v id="$1" \
      'NF >= 2 && $2 ~ /^[0-9]+$/ && now - $2 < ttl && $1 != id' \
      "$BRANCH_REFUSED_FILE" 2>/dev/null
    printf '%s\t%s\t%s\n' "$1" "$now" "$repo"; } > "$tmp" 2>/dev/null \
    && mv -f "$tmp" "$BRANCH_REFUSED_FILE"
}
BRANCH_EXCLUDE="$(branch_refused_active)"
[ -z "$BRANCH_EXCLUDE" ] || say "set aside for a day after a branch refusal, left out of the fresh pick and the WIP rework pick: $BRANCH_EXCLUDE (a redrive is kept off by its spent attempt, per PR head)"
# --- END BRANCH REFUSAL EXIT ---

# --- URGENT SLOT (ASK-3996, D25) ----------------------------------------------
# ONE DISPATCH A DAY GOES TO AN URGENT TICKET, AHEAD OF THE ROTATION. Measured
# 2026-11-08: the rotation walks home plus 7 opted-in repos, one per tick, and the
# daily budget is 3, so a repo waits up to 8 dispatches, about 2.7 days, whatever
# its tickets say. That day the Urgent ASK-3824 waited while all 3 dispatches went
# to ktlyst, consulting and Alice, 2 of them to expired parks. Priority already
# orders the pool inside a repo (ASK-248); across repos it counted for nothing.
#
# WHY ONE SLOT AND NOT STRICT PRIORITY. kipi-system alone held 3 Urgent and 62
# High tickets, so priority-first across repos would starve the client repos for
# weeks, against RULE-2026-10-30-A. One slot bounds an Urgent wait at one budget
# day. The numbers above are the day it was built, at a cap of 3; since D28 the
# cap is 96 and ASK-4008 fills every free repo each tick, so the slot now mostly
# decides which repo goes first on the day's first tick (PR #655 round 3, minor).
#
# WHY IT CANNOT JAM (the D23 scar: one refusal repeated every tick, all day). The
# slot is decided ONCE per budget day, on a tick with no dispatch yet, and the
# decision is written to its file BEFORE any repo is entered. A scan that finds
# nothing, a repo that turns out to have nothing ready, a redrive that takes the
# tick: each costs at most this one tick, and every later tick reads the file and
# runs the plain rotation. A file that cannot be written means no slot, never a
# slot that repeats.
#
# THE SCAN ASKS THE WORKER, IT DOES NOT COPY ITS RULES. Each cleared repo, in
# rotation order, gets the same dry pick this script already runs, with
# KIPI_PICK_PRIORITY=1 so the worker also names the priority of what it would
# work. The first repo whose pick is Urgent takes the slot. A second copy of
# ready() here would drift from the worker in silence.
#
# THE CURSOR IS NOT MOVED. The slot is extra to the rotation, so the repo whose
# turn was next keeps it for the next tick (SLOT_TAKEN, at cursor_set below).
#
# WHAT IT COSTS, MEASURED. One worker dry pick per cleared repo until the first
# Urgent hit, inside the turn lock, on one tick a day: 55s for 4 repos against
# the live board on 2026-11-08, so about 110s on a day with no Urgent pick in any
# of the 8 (PR #650 rounds 1 and 2 named it; accepted, since it is once a day and
# well inside the 3600s stale-lock reap).
#
# KNOWN RESIDUAL. A reviewer or red-CI redrive in the slot repo still outranks a
# fresh pick there, by design, so it can take the slot tick. Each redrive is one
# attempt per PR per head, so it cannot take the slot two days running for the
# same reason.
URGENT_SLOT_FILE="$HOME/.config/kipi/dispatch-urgent-slot$COUNT_SUFFIX-$BUDGET_DAY"
SLOT_NAME=""; SLOT_PATH=""; SLOT_ISSUE=""
urgent_slot_scan() {  # fills SLOT_NAME, SLOT_PATH, SLOT_ISSUE, or leaves them empty
  local name path args out issue pri live
  live="$(live_repos 2>/dev/null)"
  while IFS=$'\t' read -r name path; do
    [ -n "$name" ] || continue
    # The same refusals the entry path below applies, so the slot never names a
    # repo that path would then refuse to enter.
    case "$path" in *[[:space:]]*|*'*'*|*'?'*|*'['*|*']'*) continue ;; esac
    if [ -n "$live" ] && printf '%s\n' "$live" | grep -qxF -- "$path"; then continue; fi
    args=""
    [ "$path" = "$REPO" ] || args="--repo $path"
    # </dev/null (PR #650 round 1): the repo list is this loop stdin, so any
    # descendant that read one line would eat a repo row, end the scan early and
    # log a healthy "no Urgent" for the whole day.
    # shellcheck disable=SC2086  # unquoted on purpose: empty must expand to nothing
    out="$(if [ -n "$args" ]; then export KIPI_TARGET_REPO="$path"; fi
           KIPI_PICK_EXCLUDE="$BRANCH_EXCLUDE" KIPI_PICK_PRIORITY=1 bash ./kipi work $args </dev/null 2>&1)"
    issue="$(printf '%s' "$out" | grep -oE '\[dry\] would work ASK-[0-9]+' | grep -oE 'ASK-[0-9]+' | head -1)"
    [ -n "$issue" ] || continue
    pri="$(printf '%s\n' "$out" | grep -E "\[dry\] pick priority $issue [0-9]+\$" | head -1 | awk '{print $NF}')"
    if [ "$pri" = "1" ]; then
      SLOT_NAME="$name"; SLOT_PATH="$path"; SLOT_ISSUE="$issue"
      return 0
    fi
  done <<SLOTEOF
$PICKS
SLOTEOF
  return 0
}
if [ "$DISPATCHED_TODAY" = "0" ] && [ ! -e "$URGENT_SLOT_FILE" ] && [ -n "$PICKS" ]; then
  urgent_slot_scan
  SLOT_STAMP="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  if [ -n "$SLOT_ISSUE" ]; then
    if printf 'taken %s %s %s\n' "$SLOT_ISSUE" "$SLOT_NAME" "$SLOT_STAMP" > "$URGENT_SLOT_FILE" 2>/dev/null; then
      say "urgent slot: $SLOT_ISSUE in $SLOT_NAME goes first today, ahead of the rotation (ASK-3996); the rotation cursor stays where it is"
    else
      say "urgent slot: could not record the slot in $URGENT_SLOT_FILE, so it is not taken; the rotation runs as usual"
      SLOT_NAME=""; SLOT_PATH=""; SLOT_ISSUE=""
    fi
  else
    printf 'none %s\n' "$SLOT_STAMP" > "$URGENT_SLOT_FILE" 2>/dev/null
    say "urgent slot: no cleared repo would pick an Urgent ticket first today; the rotation runs as usual"
  fi
fi
# --- END URGENT SLOT ---

TARGET_NAME=""
TARGET_PATH=""
# THE PER-REPO RULE IS ENFORCED HERE, WHERE A REPO IS CHOSEN (sp-e45251f7).
# A repo that already has a live converge is SKIPPED rather than aborting the
# cycle, so the rotation continues to the next repo instead of the whole fleet
# stalling behind one busy one -- skipping is the entire throughput win, and an
# early `exit 0` here would leave the cap at 1 by another name.
LIVE_REPOS="$(live_repos)"
SHARED_NAME=""; SHARED_PATH=""

# SUPERSEDED IN PART, 2026-12-15 (ASK-7123, RULE-2026-12-15-PARALLEL). Founder:
# "Sequential when we have to, and parallel, concurrent when we can." The reason
# for one-run-per-repo below was always that dispatch could not see which files
# an issue touches. Now it can: when every repo is busy, the first busy repo in
# rotation order is remembered as SHARED_PATH, and a second run starts there
# only if parallel_eligibility.py says the picked issue is independent of every
# live run in that repo (disjoint DoR Files, no blocks/duplicate link, disk over
# the floor). Anything it cannot prove stays sequential, which is the old rule.
# A free repo still always goes first: cross-repo runs cannot conflict at all.
#
# ONE LIVE RUN PER REPO, for every run DISPATCH LAUNCHES. Founder decision
# 2026-08-15 [USER-DIRECTED], recorded in ASK-811: asked whether two agents may
# work one repo at once, the answer was "no, only one per repo".
#
# NOT THE WORD "ABSOLUTE", AND THE PRECISION IS THE POINT (codex major, PR #178).
# This binds what dispatch itself starts, because the ledger is the only thing
# that can say WHICH REPO a run is in. A converge started by hand carries its
# target repo in an env var; environment is not in the process table, so no
# pgrep can attribute it, and such a run does not mark its repo busy. A failed
# ledger write leaves the same hole, loudly -- record_live_run pages when it
# cannot record. Calling the rule absolute would promise a guarantee the
# mechanism cannot keep, which is how someone later raises the cap believing
# they are safe. The residual is ASK-824.
#
# A repo with a live run is SKIPPED and the rotation continues to the next repo.
# If every dispatchable repo is busy, this cycle enters nothing and the next
# 900s tick tries again. There is no fallback; that is the point of the decision.
#
# WHAT THIS COSTS, STATED PLAINLY. test-ci-redrive 14g was written because a live
# converge used to starve the ready queue: a redrive offered the already-live
# issue, NEXT was overwritten with it, and the issue that WAS dispatchable was
# thrown away every heartbeat. Under this rule a busy repo genuinely does defer
# its other ready issues. The difference from that scar is that the deferral is
# now DELIBERATE, LOGGED, and costs no budget -- the issue stays ready and is
# picked up as soon as the repo frees. 14g is updated to assert exactly that,
# because the protection worth keeping is "nothing is silently consumed", not
# "something is always dispatched".
#
# The conflict risk this removes is the reason: the dispatcher picks by readiness
# and has NO idea which files an issue touches, so two runs in one repo can edit
# the same region (observed 2026-07-28, ASK-223 vs live ASK-222) and hand back
# conflicting PRs for a human to untangle.
while IFS=$'\t' read -r PNAME PPATH; do
  [ -n "$PNAME" ] || continue
  # A CAPACITY PASS (ASK-7444) skips a repo already done this tick: one the
  # rotation entered and found nothing in, or one an earlier capacity pass found
  # nothing more to start in (KIPI_DISPATCH_LANE_SKIP_REPOS). Every other repo
  # counts, free or busy, and the order below holds: a free repo first, a busy one
  # only as a parallel lane. Not busy repos only (ASK-7470): on 2026-12-20
  # kipi-system's run ended mid-tick, the capacity passes looked only at busy
  # repos, and its 25 ready tickets got nothing for the tick.
  if [ "${CAPACITY_LANE:-0}" = "1" ]; then
    case " ${KIPI_DISPATCH_LANE_SKIP_REPOS:-} " in *" $PNAME "*) continue ;; esac
  fi
  # Exact line match. A substring test would let ~/projects/foo suppress
  # ~/projects/foo-bar, silently starving a repo nothing is running in.
  if [ -n "$LIVE_REPOS" ] && printf '%s\n' "$LIVE_REPOS" | grep -qxF -- "$PPATH"; then
    say "skip $PNAME: a converge run is already live in $PPATH (a free repo goes first; a busy one only gets a parallel lane, RULE-2026-12-15-PARALLEL)"
    [ -n "${SHARED_PATH:-}" ] || { SHARED_NAME="$PNAME"; SHARED_PATH="$PPATH"; }
    continue
  fi
  TARGET_NAME="$PNAME"
  TARGET_PATH="$PPATH"
  break
done <<PICKEOF
$PICKS
PICKEOF

if [ -z "$TARGET_NAME" ]; then
  if [ -n "${SHARED_PATH:-}" ]; then
    say "no free repo this cycle: every dispatchable repo already has a live run; asking whether $SHARED_NAME can take a parallel lane (RULE-2026-12-15-PARALLEL)"
  else
    say "no free repo this cycle: every dispatchable repo already has a live run; nothing entered, nothing claimed, retrying next tick"
  fi
fi
# --- END REPO SELECTION ---
# The marker is load-bearing. The test cuts this whole block out and sources it,
# and a cut that ended at PICKEOF stopped one line before the fallback -- so the
# suite tested a selection loop that could never fall back and reported the
# missing behaviour as a failure of the code rather than of the cut. That is the
# fourth incomplete-extract in this file's history; delimit explicitly.

# THE URGENT SLOT TAKES THIS TICK (ASK-3996). Applied after the rotation chose,
# so the selection loop above is untouched, and SLOT_TAKEN keeps cursor_set off.
SLOT_TAKEN=0
if [ -n "$SLOT_PATH" ]; then
  TARGET_NAME="$SLOT_NAME"; TARGET_PATH="$SLOT_PATH"; SLOT_TAKEN=1
fi

# A PARALLEL LANE IN A BUSY REPO (RULE-2026-12-15-PARALLEL). Only when nothing
# free was chosen. SHARED_LANE=1 sends the final pick through the eligibility
# gate just before launch; nothing is claimed or counted before that gate.
SHARED_LANE=0
if [ -z "$TARGET_NAME" ] && [ -n "$SHARED_PATH" ]; then
  TARGET_NAME="$SHARED_NAME"; TARGET_PATH="$SHARED_PATH"; SHARED_LANE=1
fi

if [ -z "$TARGET_NAME" ]; then
  say "no dispatchable repo this cycle"
  exit 0
fi

# Aim the worker AND the converge run at the repo whose turn this is. The worker
# resolves its own project identity from this path, so asking it what is ready
# without passing it would return the HOME repo's queue and then dispatch that
# answer against another repo -- work for one project landing in another.
#
# Two carriers for one fact, because they cross different boundaries: --repo is
# the explicit argument, and KIPI_TARGET_REPO is inherited through converge.sh,
# which forwards only its own arguments to the worker.
WORK_ARGS=""
if [ "$TARGET_PATH" != "$REPO" ]; then
  # THE HOLD IS GONE (ASK-738). It was here from sp-9421b9b7 because `gh`
  # resolves its repository from the process cwd and ignores every path variable
  # this script carries -- and line 205 cd's into the home checkout and stays. So
  # `git -C` worked in the target while `gh` answered about kipi-system. Three
  # paths did that; the worst, pr-review-agent.sh, would review the wrong repo's
  # code and post `kipi/reviewer-approved` on it, so the wrong-repo failure ran
  # through the gate itself. All three are now scoped with -R from ONE derivation
  # (repo-slug-lib.sh), and review artifacts are keyed by repo AND PR so two
  # repos' PR #42 cannot consume each other's records.
  #
  # WHAT PROTECTS CLIENT REPOS IS NOT THIS LINE, AND NEVER WAS. The HOLD was a
  # stand-in for repo-preflight.sh, which pick_list above runs BEFORE any repo
  # reaches this point. Its check 0 refused client engagement repos under the
  # founder decision of 2026-08-13 ("no. unattended agents should not reach a
  # client repo"). That decision is SUPERSEDED by RULE-2026-10-30-A: "The
  # unattended agent should and can reach client repos to work on the tickets."
  # Client repos now pass or fail the same remaining checks as every repo (kill
  # switch, hooks, pinned remote, credentials, branch protection; the dirty-tree
  # refusal was retired in ASK-3526 because the worker never uses the main checkout).
  #
  # TWO CARRIERS FOR ONE FACT, as the comment above says: --repo is the explicit
  # argument the worker parses, and KIPI_TARGET_REPO crosses the converge.sh
  # boundary by inheritance because converge forwards only its own arguments.
  # Setting one and not the other dispatches the work to the target and then
  # converges against home, which is the defect wearing the other hat.
  #
  # WHITESPACE **AND GLOB CHARACTERS** REFUSE. $WORK_ARGS is spliced unquoted into
  # `bash ./kipi work` below (it must be, so that empty expands to nothing), which
  # means the shell does BOTH word-splitting and pathname expansion on it:
  #   - a space splits the path into two wrong arguments, and the worker runs
  #     against the home repo with a garbage --repo;
  #   - a `*`, `?` or `[` is glob-expanded against the CWD, so --repo silently
  #     becomes some unrelated matching path, or the literal path if nothing
  #     matches. Either way the agent is aimed somewhere nobody chose.
  # The glob half was missed on the first cut and caught by codex on PR #146
  # (sp-b2f0627e). Loud refusal beats a silent wrong target: this decides which
  # repository an unattended self-merging loop enters.
  case "$TARGET_PATH" in
    *[[:space:]]*|*'*'*|*'?'*|*'['*|*']'*)
      say "REFUSING $TARGET_NAME: its registry path contains whitespace or a glob character ($TARGET_PATH), which cannot be passed safely as an unquoted --repo; not entering"
      exit 0 ;;
  esac
  WORK_ARGS="--repo $TARGET_PATH"
  export KIPI_TARGET_REPO="$TARGET_PATH"
  say "entering $TARGET_NAME ($TARGET_PATH) -- cleared preflight, gh scoped to its own remote"
fi
# Consume the turn HERE, not after a successful dispatch. A repo that took its turn
# and had nothing ready must still hand the next turn on, or an idle home repo
# pins the rotation and the fleet starves exactly as it does today.
# The urgent slot is extra to the rotation, so it hands no turn on (ASK-3996).
# A parallel lane and a capacity pass take a turn too (ASK-7470): when they did not, one
# busy repo was asked on every pass and got all 4 starts, 2026-12-23 3:58 to 4:20 PM PT.
[ "$SLOT_TAKEN" = "1" ] || cursor_set "$TARGET_NAME"
PASS_ENTERED="$TARGET_NAME"
PASS_REPOS="$(printf '%s\n' "$PICKS" | grep -c .)"

PICK_EXCLUDE="$(capacity_pick_exclude "$BRANCH_EXCLUDE")"
[ "${CAPACITY_LANE:-0}" != "1" ] || say "capacity lane in $TARGET_NAME: the pick leaves out ${PICK_EXCLUDE:-nothing}"
READY_IDS_FILE="${KIPI_DISPATCH_PASS_FILE:+$KIPI_DISPATCH_PASS_FILE.ready}"
[ -z "$READY_IDS_FILE" ] || : > "$READY_IDS_FILE" 2>/dev/null || READY_IDS_FILE=""
WORK_OUT="$(KIPI_READY_IDS_FILE="$READY_IDS_FILE" KIPI_PICK_EXCLUDE="$PICK_EXCLUDE" bash ./kipi work $WORK_ARGS 2>&1)"
WORK_RC=$?

# THE READY CAP'S LABELS (ASK-3950, PR #1018 codex P1). The dry pick above names a
# move ("worker: ready cap: ...") but writes nothing, and the work itself goes
# through converge --issue, which bypasses the picker, so without this pass the
# overflow is never labelled icebox and its 30-day review date never starts. It
# starts no agent and spends no model call. A failure is logged and the cycle goes
# on: the view is already cut, and the next tick retries.
if printf '%s' "$WORK_OUT" | grep -q 'worker: ready cap: '; then
  # shellcheck disable=SC2086  # $WORK_ARGS is spliced unquoted, as above
  CAP_OUT="$(KIPI_PICK_EXCLUDE="$BRANCH_EXCLUDE" bash ./kipi work $WORK_ARGS --icebox-only 2>&1)"; CAP_RC=$?
  say "ready-cap label pass (rc=$CAP_RC): $(printf '%s\n' "$CAP_OUT" | grep -E 'ready cap:|WARN' | tail -2 | tr '\n' ' ')"
fi

# An infra error (Linear down, auth expired) is environmental: it will not
# self-heal on the next heartbeat, so say so once rather than fail silently
# every 15 minutes forever. self-healing-retry.md rule 5.
# MATCHED AGAINST WHAT THE PRODUCER ACTUALLY PRINTS, verified 2026-08-02 by
# grepping linear-worker.sh rather than assuming a format. The previous pattern
# (infra_error|authentication|unauthorized) matched NONE of the real loop-stopping
# output, so a genuine Linear outage fell straight through to page_clear below --
# it did not merely fail to page, it ERASED the state that would have paged. That
# is silence dressed as health, and it is the same defect class this whole issue
# has been unpicking. A pattern I invent tests my assumption, not the system.
#
# The producer's real shapes, and whether each stops the run:
#   linear-worker.sh:417  "INFRA: linear unreachable (<exc>)."     exit 0  <- MISSED
#   linear-worker.sh:320  {"infra_error": ...} (python helper)     internal
#   linear-worker.sh:251  "INFRA: git fetch failed in <repo>."     exit 9
#   linear-worker.sh:989  "INFRA: could not create worktree ..."   continue
#   linear-worker.sh:1049 "INFRA: claim failed rc=<n> ..."         continue
# These reach us because the worker's say() is `tee -a "$LOG"`, so it writes to
# stdout as well as its log, and WORK_OUT is captured with 2>&1.
#
# DELIBERATELY NOT a bare `INFRA:` match. :989 and :1049 print an INFRA: line and
# then `continue` -- the worker keeps working -- so a prefix match would page "the
# loop is stopped" while it is demonstrably still running. Precision here is the
# difference between a real alarm and the noise this issue exists to remove.
# --- LINEAR-OUTAGE-GUARD:BEGIN ---
# A STABLE EXTRACTION ANCHOR, and it earns its keep. The test used to slice this
# block with an awk range keyed on the matcher line itself, so a mutant that
# reworded the matcher made the range match nothing: the harness bailed instead of
# asserting, and two mutants that restore the round-3 defect were reported as
# SURVIVED. A fixture must not be anchored to the text it is testing.
if printf '%s' "$WORK_OUT" | grep -qiE 'INFRA: linear unreachable|infra_error|authentication|unauthorized'; then
  say "infra error from kipi work: $(printf '%s' "$WORK_OUT" | head -3 | tr '\n' ' ')"
  page_once linear-down "kipi dispatch: Linear is unreachable or auth expired, so NO issues can be picked up. The loop is stopped, not slow. Do: run \`bash kipi work\` by hand and check the Linear token."
  exit 1
fi
# A RUN THAT NEVER REACHED LINEAR IS NOT EVIDENCE LINEAR RECOVERED -- the same rule
# stale_check applies to a failed fetch. linear-worker.sh:251 exits BEFORE any
# Linear call and already pages the founder itself, so this must not double-page;
# it must only refrain from clearing.
# The default-branch stop (ASK-3550) sits where the fetch halt does: after the
# fetch, before Linear, self-paged by the worker. Same branch, same reason.
if printf '%s' "$WORK_OUT" | grep -qiE 'INFRA: git fetch failed|INFRA: cannot determine the default branch'; then
  say "worker stopped on an environment failure before reaching Linear; leaving linear-down state untouched (the worker pages this one itself)"
  exit 1
fi
# THE USAGE BRAKE STOPS THE RUN IN THE SAME PLACE, AND MUST BE READ THE SAME WAY
# (ASK-2010; claude review of PR #472, major 2). rc=3 is linear-worker.sh's usage
# breaker holding the bot. It fires as the FIRST thing after the argument parse,
# before the fetch, the claim and every Linear call, so a braked run is no more
# evidence that Linear recovered than a failed fetch is -- and clearing on it
# ERASES the state that would page a real outage. Silence dressed as health, the
# exact defect the guard above this line exists to close.
#
# KEYED ON THE EXIT CODE, NOT ON THE PAUSE LINE. linear-worker.sh's own header
# says a caller must never have to parse a message to tell a brake from a break,
# and a code cannot be reworded out from under this guard the way the INFRA
# strings above were. `${WORK_RC:-0}` because the test harness slices this block
# out and drives it with WORK_OUT alone; unset means "no brake", the safe read.
#
# NO PAGE and exit 0: the breaker files its own single Linear ticket on the way
# into the pause and stays quiet while it holds, and a deliberately idle loop is
# healthy, not down. Paging here would be one ticket per 15-minute beat for a
# condition already on the board.
if [ "${WORK_RC:-0}" -eq 3 ]; then
  say "worker is BRAKED by the usage breaker: it stopped before reaching Linear, so nothing was picked and this is not evidence of recovery. Leaving linear-down state untouched; the breaker files its own ticket."
  exit 0
fi
page_clear linear-down
# --- LINEAR-OUTAGE-GUARD:END ---

NEXT="$(printf '%s' "$WORK_OUT" | grep -oE '\[dry\] would work ASK-[0-9]+' | grep -oE 'ASK-[0-9]+' | head -1)"

# --- WIP-RELEASE-APPLY:BEGIN (ASK-3866, RULE-2026-11-07-A) -------------------
# The pick above is a DRY run, and this loop never runs the worker with --apply
# outside --issue: the round it launches is converge --issue, which never reaches
# the open-PR block. So a release the dry pick only NAMES would never happen, and a
# PR whose ticket is closed would stay open for good. When the dry pick
# names one, this pass applies it: the worker picks again from fresh
# state, releases at most one PR, and stops before its issue loop
# (--release-only), so it starts no agent and spends no model call. Before the
# red-CI redrive and the empty-NEXT exit, because the release matters most on
# exactly the ticks where nothing else can be picked. Its outcome is logged; a
# failed pass is logged and the cycle goes on, and the next tick retries.
if printf '%s' "$WORK_OUT" | grep -qE '\[dry\] would release PR #[0-9]+'; then
  # shellcheck disable=SC2086  # $WORK_ARGS is spliced unquoted, as above
  # The apply pass sees the same set-aside list as the dry pick that named the
  # release, or it recomputes the hold kinds without it and closes a different
  # PR than the log names (ASK-3993 follow-up, PR #651 round 2, major).
  REL_OUT="$(KIPI_PICK_EXCLUDE="$BRANCH_EXCLUDE" bash ./kipi work $WORK_ARGS --release-only --apply 2>&1)"; REL_RC=$?
  say "PR release pass (rc=$REL_RC): $(printf '%s\n' "$REL_OUT" | grep -E 'release PR #|WARN' | tail -3 | tr '\n' ' ')"
fi
# --- WIP-RELEASE-APPLY:END ---------------------------------------------------

# --- RED-CI REDRIVE (ASK-295) -----------------------------------------------
# A PR this loop opened going red is a dead end: ready() only returns
# backlog/unstarted issues, and an issue with a live PR is In Progress, so the
# fresh pick above can never return it. GitHub's notifier is then the only thing
# that noticed, and its only addressee is the repo owner -- who does not work on
# the code. Three such emails reached him on 2026-08-02.
#
# BEFORE the empty-NEXT exit, not after. Nothing ready is the ORDINARY state of
# a healthy queue, so handling the red PR only when something else was also
# waiting would leave it unhandled on exactly the quiet cycles.
#
# AHEAD of a fresh pick, because finishing an issue that already has a PR beats
# starting a new one, and because the red PR is what is generating founder mail
# right now.
#
# HERE AND NOT IN A NEW LAUNCHD JOB: every cap this needs already exists in this
# file and has been proven (the lane count, the daily budget, the liveness
# assert, page_once, one dispatch per heartbeat). A second job would be a second
# copy of all four, drifting -- and per-repo jobs die silently: the income
# scanners went dark for 6 days that way. ci-redrive.py holds its own cap of one
# attempt per PR per failure signature in the SAME attempts ledger the worker
# uses, so a handler cannot re-run a flake forever.
#
# rc 2 (gh could not answer) is NOT treated as "no red PRs": the fresh pick
# stands and the reason is logged. rc 1 is the ordinary "nothing red".
#
# THE OFFER IS NOT THE CLAIM (PR #73 review, finding 2). `redrive` writes
# nothing: it prints `<issue>\t<signature>\t<head_sha>` and leaves the ledger
# alone. This block is still ~70 lines above the launch, and one of the guards
# in between (a converge run already live for that issue) exits 0 without
# launching anything. Claiming here spent the PR's one machine attempt on a
# dispatch that never happened, and the next heartbeat then paged the founder
# with a message asserting a re-dispatch and a second CI failure, neither of
# which had occurred. The claim now happens at MARK-DISPATCHED below, past every
# guard that can still abort.
#
# AND AN OFFER MUST NOT COST THE FRESH PICK ITS SLOT (PR #73 review r2, finding
# 2). NEXT is overwritten below, and the duplicate-dispatch guard ~40 lines down
# exits 0 without launching anything when a converge for that issue is already
# live. So a red PR whose converge was still running discarded the ready issue
# that WAS dispatchable -- every heartbeat, for the whole run.
#
# Fixed where the decision is made, not here: ci-redrive.py's converge_live()
# reads the same `ps -Ao args=` command line the guard below matches and does not
# OFFER a candidate that is already in flight, so NEXT keeps the fresh pick. A
# second liveness rule spelled out in this file is the drift this repo keeps
# paying for, and only the Python side can also suppress the founder page (that
# page is finding 1). Its stderr lands in this log, so the skip is visible here.
REDRIVE="$REPO/q-system/.q-system/scripts/ci-redrive.py"
REDRIVE_NEXT=""; REDRIVE_SIG=""; REDRIVE_SHA=""; REDRIVE_BRANCH=""; REDRIVE_PR=""
if [ -f "$REDRIVE" ]; then
  REDRIVE_LINE="$(KIPI_NOTIFY="$NOTIFY" python3 "$REDRIVE" \
                    --repo-dir "$TARGET_PATH" redrive 2>>"$LOG")"
  REDRIVE_RC=$?
  if [ "$REDRIVE_RC" = "0" ] && [ -n "$REDRIVE_LINE" ]; then
    REDRIVE_NEXT="$(printf '%s' "$REDRIVE_LINE" | cut -f1)"
    REDRIVE_SIG="$(printf '%s' "$REDRIVE_LINE" | cut -f2)"
    REDRIVE_SHA="$(printf '%s' "$REDRIVE_LINE" | cut -f3)"
    # The branch the selected PR is ACTUALLY on, as the selector read it, and the
    # PR number so the refusal can name it. Kept for the same reason REVIEW_BRANCH
    # is kept below: branch_guard must not ask gh a question it has just been
    # answered -- see its FROM THE SELECTOR note. Empty when ci-redrive could not
    # confirm the head lives in this repo, which branch_guard reads as "no earlier
    # observation" and handles on its fail-open arm.
    REDRIVE_BRANCH="$(printf '%s' "$REDRIVE_LINE" | cut -f4)"
    REDRIVE_PR="$(printf '%s' "$REDRIVE_LINE" | cut -f5)"
    say "red-CI redrive: handing $REDRIVE_NEXT back to its agent ahead of the fresh pick${NEXT:+ ($NEXT waits)}"
    NEXT="$REDRIVE_NEXT"
  elif [ "$REDRIVE_RC" = "2" ]; then
    say "red-CI redrive: gh could not read PR state in $TARGET_NAME -- fresh pick stands, nothing claimed"
  fi
fi

# --- REVIEWER REDRIVE (ASK-352) ----------------------------------------------
# The OTHER half of a failing status check. ci-redrive.py above deliberately
# EXCLUDES the reviewer's own verdict slots from what it calls red CI, and that
# exclusion stays -- including them re-dispatched PRs whose build was passing
# (PR #73, live). But its docstring justified the exclusion by asserting the
# reviewer's Linear comment already caused a re-dispatch, and no such selector
# existed. Six PRs sat parked ~29 hours. This is that selector: one consumer per
# event, neither reading the other's slot.
#
# AFTER ci-redrive AND ONLY IF IT PASSED. Red CI outranks a reviewer refusal --
# a build that does not compile makes any review of it moot, and re-reviewing a
# broken tree spends a codex call to be told the build is broken.
#
# TWO ACTIONS, NOT ONE, and this is the whole reason the selector exists. A
# `failure` on the reviewer slot means either "someone objected" (rework: the
# review is the spec) or "nobody read the code" (re-review: there is no spec).
# The verdict does not separate them -- PR #80 recorded REQUEST CHANGES from the
# prompt's own echoed grading rule. review-redrive.py reads the `usable` key
# pr-review-agent.sh now persists, and answers with the action.
#
# rc 2 (gh could not answer) leaves the fresh pick standing, same as above.
REVIEW_REDRIVE="$REPO/q-system/.q-system/scripts/review-redrive.py"
REVIEW_ACTION=""; REVIEW_NEXT=""; REVIEW_PR=""; REVIEW_SHA=""; REVIEW_BRANCH=""
if [ -z "$REDRIVE_NEXT" ] && [ -f "$REVIEW_REDRIVE" ]; then
  REVIEW_LINE="$(python3 "$REVIEW_REDRIVE" --repo-dir "$TARGET_PATH" select 2>>"$LOG")"
  REVIEW_RC=$?
  if [ "$REVIEW_RC" = "0" ] && [ -n "$REVIEW_LINE" ]; then
    REVIEW_ACTION="$(printf '%s' "$REVIEW_LINE" | cut -f1)"
    REVIEW_NEXT="$(printf '%s' "$REVIEW_LINE" | cut -f2)"
    REVIEW_PR="$(printf '%s' "$REVIEW_LINE" | cut -f3)"
    REVIEW_SHA="$(printf '%s' "$REVIEW_LINE" | cut -f4)"
    # The branch the selected PR is ACTUALLY on, as the selector read it. Kept so
    # branch_guard below need not ask gh the same question a second time -- see
    # its FROM THE SELECTOR note.
    REVIEW_BRANCH="$(printf '%s' "$REVIEW_LINE" | cut -f5)"
    say "reviewer redrive: $REVIEW_NEXT PR #$REVIEW_PR needs $REVIEW_ACTION${NEXT:+ ($NEXT waits)}"
    NEXT="$REVIEW_NEXT"
  elif [ "$REVIEW_RC" = "2" ]; then
    say "reviewer redrive: gh could not read PR state in $TARGET_NAME -- fresh pick stands, nothing claimed"
  fi
fi

if [ -z "$NEXT" ]; then
  # "nothing ready (90 ready issue)" on 2026-12-23: the worker had said GitHub did not answer.
  case "$WORK_OUT" in
    *"GitHub does not answer"*) say "could not read GitHub, so nothing started here ($(printf '%s' "$WORK_OUT" | grep -oE '[0-9]+ ready issue' | head -1)); the next pass asks again" ;;
    *) say "nothing ready ($(printf '%s' "$WORK_OUT" | grep -oE '[0-9]+ ready issue' | head -1))" ;;
  esac
  # Only when the worker answered (rc 0) and printed a count: an infra failure or a
  # changed line is no evidence the repo is empty, so it is asked again next pass.
  READY_N="$(printf '%s' "$WORK_OUT" | grep -oE 'worker: [0-9]+ ready issue' | head -1 | grep -oE '[0-9]+')"
  case "$WORK_OUT" in *"GitHub does not answer"*) READY_N="" ;; esac   # its count says nothing about the repo
  # shellcheck disable=SC2086  # PICK_EXCLUDE is one space-joined list of ids
  [ "$WORK_RC" != "0" ] || [ -z "$READY_N" ] || ! empty_repo_count_is_whole "$TARGET_PATH" $PICK_EXCLUDE \
    || empty_repo_note "$TARGET_NAME" "$READY_N"
  exit 0
fi
empty_repo_note "$TARGET_NAME" ""   # it has a ticket to start, so it is not asked last

# Belt and braces against the race between dispatch and the In Progress
# transition: two converge runs on one issue would fight over one worktree.
#
# NOT pgrep, and NOT \b (PR #39 review, finding 2). BSD pgrep reads `\b` as a
# literal `b`, so this guard has never fired on macOS -- the only platform it
# runs on. It was harmless while every dispatched child was being reaped
# instantly; the moment children survive (the fix below), it becomes reachable
# and lets a second converge start on an issue that already has one. Same
# `ps -Ao args=` form and same [c] self-match guard as the liveness check.
# NO PIPE INTO grep -q, and that is the whole point (PR #39 review r3,
# finding 1). `ps ... | grep -q` under `set -o pipefail` fires only sometimes:
# grep -q exits the instant it matches, ps then takes SIGPIPE and dies 141, and
# pipefail makes 141 the status of the whole pipeline -- so the `if` does NOT
# run its body. Whether ps has finished writing before grep leaves is a race,
# so the guard worked load-dependently, which is worse than never working
# because it looks fine when you test it by hand.
#
# A snapshot into a variable plus bash's own =~ removes the pipeline entirely,
# so there is nothing to SIGPIPE and nothing for pipefail to poison. It also
# removes the need for the [c] self-match trick: with no grep process there is
# no grep command line in the table to match.
PS_SNAPSHOT="$(ps -Ao args= 2>/dev/null || true)"
if [[ "$PS_SNAPSHOT" =~ converge\.sh\ --issue\ ${NEXT}([[:space:]]|$) ]]; then
  say "skip $NEXT: a converge run for it is already live"
  ticket_not_started
  exit 0
fi

# --- BRANCH TARGET GUARD (ASK-358) -------------------------------------------
# Refuse to dispatch an issue whose work would land on a branch no open PR is on.
#
# THE DEFECT, measured on ASK-352. converge.sh:83 derives the branch it commits
# into from the issue id alone -- BRANCH="sana/$(lower ISSUE)". ASK-352 has TWO
# branches: sana/ask-352 backs PR #90, which is CLOSED, and sana/ask-352-clean
# backs PR #91, which is open. So a rework dispatched for ASK-352 commits onto
# the closed branch, where no PR and no reviewer will ever read it. Silent
# wrong-target is worse than a stall: the work looks done and is unreachable.
#
# ON EVERY DISPATCH, NOT ONLY THE REDRIVE ONES. The reviewer redrive is where the
# defect was found, but the naming rule is converge's and converge runs for the
# fresh pick too -- a guard on one path is this repo's recurring class (two
# paths, one guarded). One chokepoint, above every selector, before the attempt
# is claimed: refusing after mark-dispatched would burn the PR's one attempt.
#
# IT REFUSES RATHER THAN RETARGETS. Retargeting means passing a branch through to
# converge, and converge.sh is not in this change's scope; more to the point, a
# dispatcher that silently rewrites where work lands is the same class of surprise
# as the bug. The refusal names the branch, so the next move is a human's and it
# is one line long.
#
# FAILS OPEN ON NOT KNOWING, closed on knowing -- the posture stale_check already
# takes on a failed fetch. rc 2 (gh could not answer) and a missing resolver both
# RUN: one gh outage must not halt the loop. rc 1 (no open PR) also runs, because
# round one legitimately has no PR yet.
#
# IT GUARDS COMMITS, SO IT SKIPS THE ONE ACTION THAT MAKES NONE (PR #211 round 1,
# MAJOR 1). A `re-review` runs pr-review-agent.sh against a PR NUMBER; converge's
# branch rule never applies to it and it cannot land work anywhere. Refusing one
# parks a PR overnight over a condition it structurally cannot cause -- and a
# gate that blocks the harmless case is a gate that gets switched off. `rework`
# and the fresh pick both become a converge, so both stay guarded.
#
# FROM THE SELECTOR, NOT FROM A SECOND QUERY (PR #211 round 1, MAJOR 3; extended
# to the red-CI lane in round 3, MAJOR 2). When EITHER redrive picked this issue
# it already READ the branch its PR is on, and asking gh again opens a window
# between the two answers: PR #91 closing in between makes the second answer "no
# open PR", the fail-open arm fires, and the work lands on precisely the branch
# this guard exists to reject. The carried value is also the more correct
# question -- it describes the PR whose one attempt is about to be spent, where a
# fresh query describes the issue's board now. The fresh pick has no earlier
# observation, so it still asks; so does a redrive whose selector could not
# confirm the head lives in this repo, which arrives as an empty carried branch.
# A REFUSAL NOBODY IS TOLD ABOUT IS A SILENT PARK (PR #211 round 2, MAJOR 2).
# Every arm below used to end in `say`, which appends to dispatch.log and nothing
# else. From outside, the guard doing its job was indistinguishable from the loop
# having nothing to do: the same candidate refused every 15 minutes, the issue
# never moving, and the queue starving behind it with nobody learning why.
#
# A branch mismatch and an ambiguous board are the two refusals here that CANNOT
# SELF-HEAL -- both need a human to rename a branch, reopen a PR, or close a
# stale one. That is what earns a page. The fail-open arms do not get one: they
# RUN the dispatch, so there is no stall to report, and paging on a gh outage is
# noise on top of an outage.
#
# page_once rather than page, because this code path fires on every beat while
# the condition holds, and `founder-notifications.md` is explicit that repeating
# "still waiting" each cycle is noise rather than a page. The dedupe (and its
# 24h re-ping) already exists above and is what makes paging from a per-beat path
# safe at all. Its matching page_clear runs on the healthy exit, or the marker
# outlives its condition and swallows the NEXT park for the whole window.
#
# ONE VERDICT, THEN ONE ACTION. The arms compute a message and fall through to a
# single exit, rather than each arm remembering to say AND page AND return. Six
# return sites each owning three obligations is how the log-only refusal survived
# round 1 in the first place.
branch_guard() {
  local expect actual rc key msg finish frc slug cap_states
  # The producer's rule, mirrored. Drift here is silent, so the anti-drift check
  # is the test asserting converge.sh still builds the branch this same way.
  # THE FINISH LANE (ASK-3829): cap_states.py is the one reader of the ladder's
  # finish branch. No REPO means a harness that only lifted the guard: there is
  # no ladder to ask, so the ordinary lane rule stands.
  BRANCH_GUARD_READ_FAILED=0
  msg=""
  finish=""; frc=4; slug=""; cap_states=""
  if [ -n "${REPO:-}" ]; then
    cap_states="$REPO/q-system/.q-system/scripts/cap_states.py"
    if [ -f "$cap_states" ]; then
      if [ -f "$REPO/q-system/.q-system/scripts/repo-slug-lib.sh" ]; then
        . "$REPO/q-system/.q-system/scripts/repo-slug-lib.sh"
        slug="$(slug_for_repo "${TARGET_PATH:-$REPO}" "${KIPI_SLUG_REGISTRY:-$REPO/instance-registry.json}" 2>/dev/null)"
      fi
      finish="$(python3 "$cap_states" finish-branch --issue "$NEXT" --slug "$slug" 2>>"${LOG:-/dev/null}")"; frc=$?
      if [ "$frc" = 0 ] && [ -z "$finish" ]; then frc=3; fi
    fi
  fi
  expect="sana/$(printf '%s' "$NEXT" | tr 'A-Z' 'a-z')"
  if [ "$frc" = 0 ]; then
    expect="$finish"
  fi
  if [ -n "$cap_states" ] && [ -f "$cap_states" ]; then
    # A finish read that never recovers must not hold one pick forever. The
    # count lives beside the paged- marks; a good read clears it.
    fails="$(dirname "${LOG:-${HOME:-/tmp}/kipi-dispatch.log}")/paged-branch-guard-$NEXT.read-failures"
    if [ "$frc" = 0 ] || [ "$frc" = 4 ]; then
      rm -f "$fails" 2>/dev/null || true
    else
      fail_n=0
      [ -f "$fails" ] && fail_n="$(sed -n '1p' "$fails" 2>/dev/null)"
      case "$fail_n" in ''|*[!0-9]*) fail_n=0 ;; esac
      fail_n=$((fail_n + 1))
      printf '%s\n' "$fail_n" > "$fails" 2>/dev/null || true
      if [ "$fail_n" -ge 3 ]; then
        rm -f "$fails" 2>/dev/null || true
        BRANCH_GUARD_READ_FAILED=0
        msg="skip $NEXT: the finish branch could not be read 3 times in a row; it is set aside for a day so other work starts"
      else
        BRANCH_GUARD_READ_FAILED=1
        msg="skip $NEXT: could not read the finish branch from the ladder state; this tick is refused and nothing is set aside for a day"
      fi
    fi
  elif [ "$frc" != 0 ] && [ "$frc" != 4 ]; then
    BRANCH_GUARD_READ_FAILED=1
    msg="skip $NEXT: could not read the finish branch from the ladder state; this tick is refused and nothing is set aside for a day"
  fi
  key="branch-guard-$NEXT"
  if [ -z "$msg" ]; then
  if [ -n "$REDRIVE_NEXT" ] && [ "$NEXT" = "$REDRIVE_NEXT" ]; then
    # THE RED-CI LANE READS ITS OWN OBSERVATION TOO (PR #211 round 3, MAJOR 2).
    # Round 2 carried the branch for the reviewer redrive only. The red-CI
    # selector read the branch and dropped it, so this lane fell through to the
    # elif below and asked gh a SECOND time -- and that second answer is the
    # fail-open one: if the PR closed between the two calls, `branch-for` says
    # "no open PR", rc 1 runs the dispatch, and the work lands on the branch this
    # guard exists to reject. Fail-open in the guard whose thesis is "refuse a
    # dispatch that would land on a branch no open PR is on" is the PR
    # contradicting itself.
    #
    # No `re-review` carve-out here: every red-CI hand-back becomes a converge,
    # so converge's naming rule always applies to it.
    if [ -n "$REDRIVE_BRANCH" ] && [ "$REDRIVE_BRANCH" != "$expect" ]; then
      msg="skip $NEXT: its open PR #$REDRIVE_PR is on $REDRIVE_BRANCH, but converge would commit onto $expect -- work there reaches no PR and no reviewer. Renaming its head branch closes the PR on GitHub, so open a new PR from a branch named $expect, or push the work to $expect and keep this PR."
    fi
  elif [ -n "$REVIEW_ACTION" ] && [ "$NEXT" = "$REVIEW_NEXT" ]; then
    if [ "$REVIEW_ACTION" != "re-review" ] && [ -n "$REVIEW_BRANCH" ] \
       && [ "$REVIEW_BRANCH" != "$expect" ]; then
      msg="skip $NEXT: its open PR #$REVIEW_PR is on $REVIEW_BRANCH, but converge would commit onto $expect -- work there reaches no PR and no reviewer. Renaming its head branch closes the PR on GitHub, so open a new PR from a branch named $expect, or push the work to $expect and keep this PR."
    fi
  elif [ -f "$REVIEW_REDRIVE" ]; then
    actual="$(python3 "$REVIEW_REDRIVE" --repo-dir "$TARGET_PATH" \
              branch-for --issue "$NEXT" 2>>"$LOG")"
    rc=$?
    case "$rc" in
      0) [ "$actual" = "$expect" ] || msg="skip $NEXT: its open PR is on $actual, but converge would commit onto $expect -- work there reaches no PR and no reviewer. Renaming its head branch closes the PR on GitHub, so open a new PR from a branch named $expect, or push the work to $expect and keep this PR." ;;
      3) msg="skip $NEXT: it maps to more than one live branch, so which one the work belongs on is a guess (see $LOG). Close the stale PR, or say which branch is current." ;;
      *) ;;
    esac
  fi
  fi
  if [ -z "$msg" ]; then
    page_clear "$key"
    return 0
  fi
  say "$msg"
  if [ "${BRANCH_GUARD_READ_FAILED:-0}" = "1" ]; then
    return 1
  fi
  page_once "$key" "kipi dispatch: $msg"
  return 1
}
# THE REFUSING TICK TAKES THE STATE OUT (ASK-3993): see BRANCH REFUSAL EXIT.
# --- PARALLEL-LANE GATE:BEGIN (ASK-7123, RULE-2026-12-15-PARALLEL) -----------
# A second run in a busy repo starts ONLY on a "parallel" verdict. Placed after the
# last NEXT rewrite (red-CI and reviewer redrives can swap the pick, and the swap
# can be the live issue itself, the test-ci-redrive 14g scar) and before anything
# is spent: no branch refusal, no redrive attempt, no budget slot. Exit 1 and any
# other code mean sequential. The issue stays ready for when the repo frees.
PARALLEL_PY="$REPO/q-system/.q-system/scripts/parallel_eligibility.py"
parallel_lane_gate() {
  local live verdict rc
  [ "${SHARED_LANE:-0}" = "1" ] || return 0
  live="$(live_issues_in "$TARGET_PATH")"
  if [ ! -f "$PARALLEL_PY" ]; then
    say "parallel lane: $PARALLEL_PY missing; $NEXT waits for $TARGET_NAME to free (sequential)"
    return 1
  fi
  verdict="$(python3 "$PARALLEL_PY" decide --candidate "$NEXT" --live "$live" ${PARALLEL_ISSUES_JSON:+--issues-json "$PARALLEL_ISSUES_JSON"} </dev/null 2>>"$LOG")"
  rc=$?
  if [ "$rc" -eq 0 ]; then
    say "parallel lane in $TARGET_NAME: $verdict"
    return 0
  fi
  say "parallel lane in $TARGET_NAME refused (rc=$rc): ${verdict:-no verdict}; $NEXT waits for the repo to free, nothing claimed"
  # A capacity pass names the refused issue and keeps `entered`, so the capacity
  # loop offers the repo's next ticket instead of stopping (ASK-7444). It cannot
  # repeat the refusal: the issue joins that loop's exclusion list.
  if [ "${CAPACITY_LANE:-0}" = "1" ]; then
    PASS_REFUSED="$NEXT"
    # ONE REFUSAL IS NOT THE REPO'S ANSWER (ASK-7444). On 2026-12-23 11:48 to 11:52 PT three
    # refusals ended the tick with 24 lanes free and more than 100 ready tickets unasked. So the
    # refusal names every conflicting ticket at once, and the next pass picks past all of them.
    local ready others
    ready="$(cat "${READY_IDS_FILE:-/dev/null}" 2>/dev/null)"
    if [ -n "$ready" ] && others="$(python3 "$PARALLEL_PY" conflicts --candidates "$ready" --live "$live" ${PARALLEL_ISSUES_JSON:+--issues-json "$PARALLEL_ISSUES_JSON"} </dev/null 2>>"$LOG")"; then
      PASS_REFUSED="$NEXT${others:+,$others}"; PASS_ASK_ON=1
      say "parallel lane in $TARGET_NAME: $(printf '%s' "$others" | tr ',' '\n' | grep -c .) of $(printf '%s' "$ready" | wc -w | tr -d ' ') ready ticket(s) conflict with $live; the next pass asks one that does not"
    fi
    return 1
  fi
  # Nothing was entered. kipi-dispatch-pinned.sh reads an empty `entered` as "no
  # free repo: stop"; left set, the fill loop re-ran this same refusal once per
  # rotation repo every saturated tick (PR #1216 review r1, minor 2).
  PASS_ENTERED=""
  return 1
}
# --- PARALLEL-LANE GATE:END ---
parallel_lane_gate || exit 0

if ! branch_guard; then
  if [ "${BRANCH_GUARD_READ_FAILED:-0}" = "1" ]; then
    say "branch refusal: $NEXT was not set aside because the ladder finish branch could not be read; the next tick retries"
    exit 0
  fi
  if [ -n "$REDRIVE_NEXT" ] && [ "$NEXT" = "$REDRIVE_NEXT" ] && [ -n "$REDRIVE_SIG" ]; then
    python3 "$REDRIVE" mark-dispatched --issue "$NEXT" --signature "$REDRIVE_SIG" \
      --head-sha "$REDRIVE_SHA" 2>>"$LOG" \
      || say "branch refusal: could not spend the red-CI attempt for $NEXT; it may be offered again next tick"
  elif [ -n "$REVIEW_ACTION" ] && [ "$NEXT" = "$REVIEW_NEXT" ]; then
    python3 "$REVIEW_REDRIVE" mark-dispatched --issue "$NEXT" --action "$REVIEW_ACTION" \
      --pr "$REVIEW_PR" --head-sha "$REVIEW_SHA" 2>>"$LOG" \
      || say "branch refusal: could not spend the reviewer attempt for $NEXT PR #$REVIEW_PR; it may be offered again next tick"
  fi
  branch_refused_record "$NEXT" "${TARGET_PATH:-${REPO:-}}" \
    && say "branch refusal: $NEXT is set aside for a day, so the next tick picks other work; after that the guard re-tests it" \
    || say "branch refusal: could not record $NEXT in $BRANCH_REFUSED_FILE; the next tick may pick it again"
  ticket_not_started
  exit 0
fi

# --- RED-CI REDRIVE: MARK-DISPATCHED (ASK-295) -------------------------------
# Past every guard that can still abort, and immediately before the launch. This
# is where the PR's one machine attempt is spent, and the call is the atomic
# gate: rc 0 means this run owns the attempt, rc non-zero means another run
# already claimed it (or the ledger could not be written, which is the same
# answer -- nothing was recorded, so nothing may act as though it was).
if [ -n "$REDRIVE_SIG" ] && [ "$NEXT" = "$REDRIVE_NEXT" ]; then
  if ! python3 "$REDRIVE" mark-dispatched --issue "$NEXT" \
       --signature "$REDRIVE_SIG" --head-sha "$REDRIVE_SHA" 2>>"$LOG"; then
    say "red-CI redrive: the attempt for $NEXT is already claimed -- not dispatching"
    ticket_not_started
    exit 0
  fi
fi

# Same contract for the reviewer redrive (ASK-352): the OFFER above wrote
# nothing, and THIS is the atomic claim. rc non-zero means another run owns it,
# or the ledger could not be written -- the same answer either way, because
# nothing was recorded so nothing may act as though it was. The cap is one
# attempt per PR per action per HEAD SHA, so a PR that pushes a real fix is
# eligible again while a re-review that keeps coming back phantom at the same sha
# is not retried.
if [ -n "$REVIEW_ACTION" ] && [ "$NEXT" = "$REVIEW_NEXT" ]; then
  if ! python3 "$REVIEW_REDRIVE" mark-dispatched --issue "$NEXT" \
       --action "$REVIEW_ACTION" --pr "$REVIEW_PR" --head-sha "$REVIEW_SHA" 2>>"$LOG"; then
    say "reviewer redrive: the $REVIEW_ACTION attempt for $NEXT PR #$REVIEW_PR is already claimed -- not dispatching"
    ticket_not_started
    exit 0
  fi
fi

# Count BEFORE launching. Counting after would let a crash between the two
# hand out a free dispatch every heartbeat -- the budget must fail closed.
printf '%s' "$((DISPATCHED_TODAY + 1))" > "$COUNT_FILE"

PASS_DISPATCHED="$NEXT"
say "${LANE_TAG}dispatching $NEXT (live=$LIVE rounds=$MAX_ROUNDS budget=$((DISPATCHED_TODAY + 1))/${DAILY_MAX:-none} lane=$DISPATCH_LANE)"

# THE CHILD NEEDS ITS OWN SESSION, AND THIS IS NOT A STYLE CHOICE.
#
# This was `nohup ... & disown`, which is correct in an interactive shell and
# WRONG under launchd. launchd reaps the job's whole process group when the main
# process exits; nohup only blocks SIGHUP, so the converge was killed the instant
# this script returned. Every launchd dispatch since the dispatcher was installed
# died that way, and the failure was invisible by construction: the log file is
# created by the redirect before the child dies, so it exists and is 0 bytes,
# `say "dispatched $NEXT"` still runs, and the budget counter is already spent.
# The loop reported four healthy dispatches of ASK-224 on 2026-07-28 and did no
# work at all -- it only spent the subscription.
#
# PROVEN, not reasoned about. A launchd job whose only act was
# `nohup bash -c "sleep 25; touch F" & disown; exit`:
#     under launchd   F never written  (child killed)
#     same script from an interactive shell   F written (child survived)
# and with the setsid form below, under launchd, F is written.
#
# macOS ships no setsid(1), so python3 is how setsid(2) gets called. A new
# session means a new process group with no controlling terminal, which is
# outside the group launchd tears down.
CONVERGE_LOG="$HOME/.config/kipi/converge-$NEXT.log"
# A RUN BOUNDARY, because the log is appended (PR #39 review, finding 3). The
# failure page points the operator at this file; without a marker they cannot
# tell where a re-dispatch's output starts and are reading the previous run's
# tail as if it were this one's.
printf '\n===== dispatch %s  %s  rounds=%s =====\n' \
  "$NEXT" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$MAX_ROUNDS" >> "$CONVERGE_LOG"

# WHAT THIS DISPATCH ACTUALLY RUNS (ASK-352). Converge for everything except a
# reviewer redrive that asked for a RE-REVIEW, where the right action is another
# review and not another rework round: the PR is parked because nobody read the
# code, so there are no findings for a converge to work from and it would come
# back to this same failing slot having spent a full round.
#
# --post is required and is the point. Without it the reviewer writes a verdict
# record and never touches the commit status, so the slot that parked the PR
# stays failing and the next heartbeat picks the same PR again -- a loop that
# looks like progress. --invoker labels it dispatcher-driven (sp-53aad86f), so a
# hand-run review can never pass as evidence the loop closed itself.
#
# ONE ARRAY, EXPANDED ONCE BELOW. The launch machinery underneath (setsid, the
# pid capture, the liveness assert) is proven and is not duplicated per action;
# only the argv differs.
DISPATCH_ARGV=(./kipi converge --issue "$NEXT" --max-rounds "$MAX_ROUNDS")
if [ "$REVIEW_ACTION" = "re-review" ] && [ "$NEXT" = "$REVIEW_NEXT" ]; then
  DISPATCH_ARGV=(bash "$REPO/q-system/.q-system/scripts/pr-review-agent.sh" \
                 "$REVIEW_PR" --issue "$NEXT" --post)
  export KIPI_REVIEW_INVOKER="dispatcher"
fi

CHILD_PID="$(python3 - "$CONVERGE_LOG" \
         "${DISPATCH_ARGV[@]}" <<'PY'
import subprocess, sys
log_path, argv = sys.argv[1], sys.argv[2:]
# Append, never truncate: a re-dispatch of the same issue must not erase the
# evidence of the previous run (the burst incident truncated a live log with >).
log = open(log_path, "ab", buffering=0)
p = subprocess.Popen(argv, stdout=log, stderr=log, start_new_session=True)
# The PID is the whole point: the caller has to watch THE CHILD IT LAUNCHED,
# not "some converge for this issue". `kipi` runs converge.sh with bash rather
# than exec, so this pid stays alive exactly as long as the run does.
print(p.pid)
PY
)"
RC=$?
# RECORD BEFORE THE LIVENESS WAIT, NOT AFTER (sp-e45251f7). The assert below
# watches the child for 10 seconds. Recording after it would leave a window in
# which this repo has a live run that live_repos() cannot see, and a concurrent
# tick landing in that window would pick the same repo -- rebuilding the very
# same-file collision the per-repo rule exists to prevent. A row for a child that
# dies immediately costs nothing: live_repos() drops it on the next read, because
# the pid is gone.
case "$CHILD_PID" in
  ''|*[!0-9]*) : ;;
  *) PASS_PID="$CHILD_PID"; record_live_run "$CHILD_PID" "$NEXT" "${TARGET_PATH:-$REPO}" ;;
esac
compact_live_ledger
if [ "$RC" -ne 0 ]; then
  # A launch that failed must NOT report success -- that is the same shape as
  # the bug above. The budget slot is already spent, so say so plainly.
  say "FAILED to launch converge for $NEXT (rc=$RC); the budget slot is spent"
  page "kipi dispatch: could not launch the converge run for $NEXT, so NO work is happening even though the loop looks alive. Do: run \`bash kipi-dispatch.sh\` by hand and read the error."
  exit 1
fi

# PROVE IT IS ALIVE BEFORE CLAIMING IT. The whole defect above was a dispatch
# that reported success into a void, so the report is now evidence-backed: the
# process either shows up in the table or the founder hears about it.
#
# NOT `pgrep -f "...$NEXT\b"`. \b is a GNU regex extension and BSD pgrep (macOS,
# where this actually runs under launchd) does not honour it, so that pattern
# never matches and a HEALTHY run gets reported as died -- a false alarm is how
# an alert earns itself muted. The boundary is done in grep, which does support
# it, against `pgrep -fl` output.
#
# WATCH THE PID, NOT THE PROCESS TABLE (PR #39 review, finding 1). Asking "is
# some converge for this issue running?" lets an UNRELATED live converge answer
# on the dead child's behalf -- which is the exact silent-success hole this
# check exists to close, rebuilt one layer up. The reachable chain the reviewer
# walked: the duplicate guard above was dead on macOS, so a second converge
# started while one was live, converge.sh refused the claim and that child died
# instantly, and the table still held converge #1. Success reported, budget
# spent, nobody paged.
#
# `kill -0` sends no signal; it only asks whether the pid is still there.
# Checked every second rather than once, so a child that dies at t+4 is caught
# too -- "alive at least once" would pass a run that fell over immediately after
# starting, which is most of the ways this actually fails.
DISPATCH_OK=0
case "$CHILD_PID" in
  ''|*[!0-9]*)
    say "DISPATCH DIED: no child pid was returned for $NEXT"
    ;;
  *)
    DISPATCH_OK=1
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      if ! kill -0 "$CHILD_PID" 2>/dev/null; then DISPATCH_OK=0; break; fi
      sleep 1
    done
    ;;
esac
if [ "$DISPATCH_OK" -eq 1 ]; then
  say "dispatched $NEXT (confirmed running)"
else
  say "DISPATCH DIED: $NEXT was launched but no converge process is alive after 10s"
  page "kipi dispatch: $NEXT was launched but died immediately -- the loop is spending budget and doing no work. Do: check ~/.config/kipi/converge-$NEXT.log and whether launchd is reaping the child."
  PASS_PID=""  # no run, so the next pass has none to count
  exit 5  # kipi-dispatch-pinned.sh goes on after one of these (ASK-7444)
fi
exit 0
