#!/usr/bin/env bash
# review-risk-lib.sh -- approval by risk for pr-review-agent.sh (ASK-7787).
#
# Sourced, never run. Four functions, each called from one line in
# pr-review-agent.sh's post_reviewer_status, so the agent's own logic (rounds,
# cap, verdict) is untouched:
#
#   risk_hold <sha>     before an approval is written to kipi/reviewer-approved.
#                       Returns 1 and sets RISK_HOLD when the change is HIGH risk
#                       (review-tier.py --risk) and no second signal exists yet.
#                       The caller then posts PENDING, never success.
#   risk_kick_second_seat <sha>
#                       starts the advisory engine (--engine codex) on a
#                       DIFFERENT seat than the one that approved, once per sha.
#                       That run is the consumer of a hold: nothing else would
#                       ever produce the second signal, and a hold with no
#                       consumer is a PR stuck forever.
#   risk_promote <sha>  after the advisory engine posts its own approval: if the
#                       gating record approves this sha and the gate now allows
#                       it, post kipi/reviewer-approved=success.
#   risk_demote <sha>   after the advisory engine refuses this sha (findings, or
#                       its review cap): the held approval stops being one. See
#                       the function below.
#
# WHY A PENDING AND NOT A FAILURE: the reviewer found nothing. A failure reads as
# findings; a pending reads as "not yet", which is the truth (same choice as the
# round cap's status).
#
# Scar: rca-compounding-problems-umbrella-2026-12-20 root cause 4 (launchd and
# plist fixes patched per site, each one verified only by its own test) and
# rca-chief-and-queue-circling-2026-12-21 root cause 4 (ASK-3970 pin and ASK-6072
# hooks each created the next failure class). Both merged on one approval.

# Changed paths of the PR, one per line. Empty on any failure: the caller then
# treats the change as HIGH (fail closed).
_risk_paths() {
  # shellcheck disable=SC2086  # KIPI_GH_REPO_ARGS is a word list by design
  gh pr diff "$PR" $KIPI_GH_REPO_ARGS --name-only 2>/dev/null
}

risk_hold() {
  RISK_HOLD=""
  local sha="$1" tier="$SCRIPT_DIR/review-tier.py" paths out rc=0
  # A fixture that copies only some libs has no classifier. Production ships both
  # files in the same skeleton sync, so this branch is the test world only.
  [ -f "$tier" ] || { echo "  WARN: review-tier.py missing; no risk check" >&2; return 0; }
  paths="$(mktemp "${TMPDIR:-/tmp}/risk-paths.XXXXXX")"
  _risk_paths > "$paths"
  out="$(python3 "$tier" --risk --paths-file "$paths" --sha "$sha" \
           --primary-record "$(verdict_record_path "$OUT_DIR" "$REVIEW_SLUG" "$PR")" \
           --second-record "$(verdict_record_path "$OUT_DIR/codex" "$REVIEW_SLUG" "$PR")" \
           --receipts "${KIPI_LIVE_RECEIPTS:-$HOME/.config/kipi/chief-live-checks/receipts.jsonl}" \
           --issue "${ISSUE:-}" 2>&1)" || rc=$?
  rm -f "$paths"
  [ "$rc" = 0 ] && { echo "  risk: $out"; return 0; }
  RISK_HOLD="$(printf '%s' "$out" | tail -1 | cut -c1-90)"
  echo "  risk hold on ${sha:0:12}: $out"
  return 1
}

# A SEAT THAT DIES IS STARTED ONCE MORE, THEN THE HOLD ENDS (ASK-7787). The kick
# used to be one shot per sha and nothing read its outcome, so a second seat that
# crashed or was killed left the hold with no consumer (#1304, 2026-12-21: its codex
# review file was 0 bytes and no verdict was ever written). The watcher below is the
# consumer of the seat's exit: no verdict at this sha means one more start, then
# risk_demote with "dead". At most two starts per sha. The stamp holds
# "<starts> <watcher pid>", so a later call on the same sha can tell a seat that is
# still running from one that is spent. A spent seat sets RISK_SEAT_SPENT, and
# post_reviewer_status demotes after its own pending post, so the last word on
# GitHub is the failure, not the hold.
# ANSWERED MEANS A VERDICT (PR #1394 round 1, major). A record that only names the sha,
# such as {"verdict": "", "usable": false} from a seat that died after writing it, is
# not an answer: counting it skipped both the retry and the demotion, so the hold stayed.
# ANSWERED ASKS review-tier.py second_signal's OWN QUESTION (PR #1399 second seat, the
# same finding class as #1394): a verdict from a reviewed_by that is set, is not
# light-lane and differs from the primary record's. A same-model verdict is the primary
# opinion twice; counting it as an answer ended the watcher while the gate still held.
_risk_seat_answered() {   # _risk_seat_answered <sha>: another model's usable verdict at this sha
  python3 -c 'import json,sys
def load(p):
    try:
        d = json.load(open(p))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}
d, prim = load(sys.argv[1]), load(sys.argv[3])
s_by, p_by = d.get("reviewed_by") or "", prim.get("reviewed_by") or ""
ok = (d.get("head_sha") == sys.argv[2] and d.get("usable") is True and bool(d.get("verdict"))
      and bool(s_by) and s_by != "light-lane" and s_by != p_by)
sys.exit(0 if ok else 1)' \
    "$(verdict_record_path "$OUT_DIR/codex" "$REVIEW_SLUG" "$PR")" "$1" \
    "$(verdict_record_path "$OUT_DIR" "$REVIEW_SLUG" "$PR")" 2>/dev/null
}

_risk_seat_run() {   # _risk_seat_run <sha> <seat>: one advisory run, in the foreground
  local sha="$1" seat="$2"
  if [ -n "${KIPI_RISK_SECOND_SEAT_KICK:-}" ]; then
    KIPI_ROUTE_SEAT="$seat" $KIPI_RISK_SECOND_SEAT_KICK "$PR" "$sha" >/dev/null 2>&1 || true
    return 0
  fi
  local args=("$PR" --engine codex --post)
  [ -n "${ISSUE:-}" ] && args+=(--issue "$ISSUE")
  [ -n "${TARGET_REPO_ARG:-}" ] && args+=(--repo "$TARGET_REPO_ARG")
  KIPI_ROUTE_SEAT="$seat" bash "$SCRIPT_DIR/pr-review-agent.sh" "${args[@]}" >/dev/null 2>&1 || true
}

_risk_seat_watch() {   # _risk_seat_watch <sha> <seat> <stamp> [retry]
  local sha="$1" seat="$2" stamp="$3"
  if [ "${4:-}" != retry ]; then
    _risk_seat_run "$sha" "$seat"
    _risk_seat_answered "$sha" && return 0
  fi
  # "2" ONLY ONCE THE SECOND START IS REAL (PR #1398 round 1, major). Written before the
  # backoff, a watcher killed in its sleep left "2" after one start, and the next run read
  # the seat as spent. During the wait the stamp says "1 <this watcher>", so a run that
  # finds this watcher dead takes the retry itself.
  printf '1 %s\n' "${BASHPID:-$$}" > "$stamp"
  # NOT INTO THE SAME OUTAGE (PR #1379 round 2): a seat that died for a machine reason
  # (no runner, runner and fallback both down) leaves no record, and a retry seconds
  # later meets the same outage and then withdraws the approval. The retry waits first.
  sleep "${KIPI_RISK_SEAT_RETRY_WAIT_S:-1800}"
  printf '2 %s\n' "${BASHPID:-$$}" > "$stamp"
  _risk_seat_run "$sha" "$seat"
  _risk_seat_answered "$sha" && return 0
  risk_demote "$sha" dead
}

# THE CLAIM IS ATOMIC (PR #1399 round after rung 3, major; first seen as #1398's
# nonblocking major): reading the stamp and writing it were two steps, so two runs on
# one head could both see "1 <dead pid>" and both take the retry, a third start. A
# mkdir lock is atomic on one filesystem: the run that makes it decides and writes its
# claim, then releases it before any seat starts, so no lock is held across a review.
_risk_seat_lock() {   # _risk_seat_lock <stamp>: 0 when this run holds the claim
  local lock="$1.lock"
  mkdir -p "$(dirname "$1")" 2>/dev/null || return 1
  mkdir "$lock" 2>/dev/null && return 0
  # A lock left by a run that died inside the few lines below is stale after 5 minutes.
  [ -n "$(find "$lock" -maxdepth 0 -mmin +5 2>/dev/null)" ] && rmdir "$lock" 2>/dev/null \
    && mkdir "$lock" 2>/dev/null && return 0
  return 1
}

risk_kick_second_seat() {
  RISK_SEAT_SPENT=""
  [ "${REPLAY:-0}" = "1" ] && return 0
  local sha="$1" stamp starts pid action=""
  stamp="${KIPI_STATE_DIR:-$HOME/.local/state/kipi}/risk-second-seat/${REVIEW_SLUG:-repo}__pr-$PR.$sha"
  if ! _risk_seat_lock "$stamp"; then
    echo "  second seat for ${sha:0:12}: another run holds the claim; it decides"
    return 0
  fi
  if [ -f "$stamp" ]; then
    read -r starts pid < "$stamp" 2>/dev/null || true
    if _risk_seat_answered "$sha"; then
      echo "  second seat already answered ${sha:0:12}"
    elif [ -n "${pid:-}" ] && kill -0 "$pid" 2>/dev/null; then
      echo "  second seat still running for ${sha:0:12} (watcher pid $pid)"
    elif [ "${starts:-1}" -ge 2 ]; then
      RISK_SEAT_SPENT=1
      echo "  second seat spent for ${sha:0:12}: 2 starts, no verdict"
    elif [ -n "${pid:-}" ]; then
      # The watcher died after one start (a reboot or a kill): this run takes its retry.
      echo "  second seat watcher for ${sha:0:12} is gone after 1 start; starting the seat once more"
      action=retry
    elif [ -n "$(find "$stamp" -mmin +"$(( ${KIPI_RISK_SEAT_STALE_S:-7200} / 60 ))" 2>/dev/null)" ]; then
      # No watcher pid: a stamp from before the watcher (an empty file) or one whose
      # watcher never wrote its pid. Past the stale bound it is read as a dead watcher
      # (PR #1379 round 1: these stamps otherwise waited forever).
      echo "  second seat for ${sha:0:12} has no watcher and a stamp older than ${KIPI_RISK_SEAT_STALE_S:-7200}s; starting the seat once more"
      action=retry
    else
      echo "  second seat already started for ${sha:0:12}"
    fi
  else
    action=fresh
  fi
  # The claim names this live run until the watcher writes its own pid, so a run that
  # reads the stamp after the lock is released sees a live owner, not a dead one.
  [ -n "$action" ] && printf '1 %s\n' "$$" > "$stamp"
  rmdir "$stamp.lock" 2>/dev/null
  case "$action" in
    retry) _risk_seat_launch "$sha" "$stamp" retry ;;
    fresh) _risk_seat_launch "$sha" "$stamp" ;;
  esac
  return 0
}

_risk_seat_launch() {   # _risk_seat_launch <sha> <stamp> [retry]
  local sha="$1" stamp="$2" mode="${3:-}" seat="route" by acct_home
  # A different seat than the approver: both engines walk the same chain, so a
  # plain codex-engine run would ask the same model again.
  by="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("reviewed_by",""))' \
          "$(verdict_record_path "$OUT_DIR" "$REVIEW_SLUG" "$PR")" 2>/dev/null)"
  case "$by" in claude*|opus*|anthropic*) seat="route" ;; *) seat="claude" ;; esac
  if [ -n "${KIPI_RISK_SECOND_SEAT_KICK:-}" ]; then
    # The test seam runs the watcher in the foreground, so a fixture reads its outcome.
    _risk_seat_watch "$sha" "$seat" "$stamp" "$mode"
    return 0
  fi
  # Never from a fixture world: a run whose HOME is not the account's home would
  # start a real paid review (same guard as kick_cap_ladder).
  acct_home="$(python3 -c 'import os,pwd; print(pwd.getpwuid(os.getuid()).pw_dir)' 2>/dev/null)"
  [ -n "$acct_home" ] && [ "$HOME" = "$acct_home" ] || return 0
  ( trap '' HUP; [ -n "$mode" ] || printf '1 %s\n' "${BASHPID:-$$}" > "$stamp"
    _risk_seat_watch "$sha" "$seat" "$stamp" "$mode" ) \
    </dev/null >/dev/null 2>&1 &
  echo "  second seat started for ${sha:0:12} (seat=$seat, engine codex, watcher pid $!)"
}

risk_promote() {
  [ "${REPLAY:-0}" = "1" ] && return 0
  local sha="$1" rec v
  rec="$(verdict_record_path "$OUT_DIR" "$REVIEW_SLUG" "$PR")"
  v="$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("verdict","") if d.get("head_sha")==sys.argv[2] and d.get("usable") is True else "")' "$rec" "$sha" 2>/dev/null)"
  case "$v" in APPROVE|"APPROVE WITH NITS") ;; *) return 0 ;; esac
  risk_hold "$sha" || return 0
  local err rc=0
  err="$(reviewer_status_run gh api -X POST "repos/$STATUS_REPO_PATH/statuses/$sha" \
          -f state=success -f context=kipi/reviewer-approved \
          -f "description=$(printf '%.140s' "risk: reviewer + second signal: $v")" 2>&1 >/dev/null)" || rc=$?
  if [ "$rc" = 0 ]; then
    echo "  commit status posted: kipi/reviewer-approved=success on $sha (second signal)"
  else
    echo "  WARN: second signal present but kipi/reviewer-approved not posted on $sha: $err" >&2
  fi
}

# risk_demote <sha>
#                     the hold's other exit: called by the advisory (codex) engine
#                     run when it answers this sha with anything but an approval,
#                     or is refused at its review cap. While the hold still holds,
#                     the gating record stops saying APPROVE: its verdict becomes
#                     the second seat's (REQUEST CHANGES or BLOCK, the review file
#                     the second seat's, so a rework reads its findings), or empty
#                     when the second seat gave no verdict at this sha. The old
#                     verdict and review stay in primary_verdict / primary_review.
#                     kipi/reviewer-approved then says why: failure on findings,
#                     pending with "cap" on a refusal, so cap-ladder.py takes it.
#
# WHY THE RECORD AND NOT A NEW FLAG: every closer (linear-worker.sh rework_gate,
# converge.sh, cap-ladder.py, pr-owner.py, stall-sweep.py via approved_waits.py,
# review-redrive.py) already reads this one record. A held PR whose record still
# said APPROVE read as "approved, waits on GitHub" to all of them, and since
# ASK-3866 (#1357, #1358) that state is kept from every close and climb: #1356 and
# #1345 sat there on 2026-12-21 with nothing that would ever move them. A new flag
# would need a new reader in each of six scripts; the verdict is already read.
#
# WHY A SECOND WRITER TO THE PRIMARY RECORD IS SAFE HERE: it rewrites only when
# the record's head_sha is this sha and its verdict is still an approval, through
# a temp file and os.replace, so a primary run on a newer head is never
# overwritten and a reader never sees half a file.
risk_demote() {
  [ "${REPLAY:-0}" = "1" ] && return 0
  local sha="$1" why="${2:-}" rec sec out
  [ -n "$sha" ] || return 0
  rec="$(verdict_record_write_path "$OUT_DIR" "$REVIEW_SLUG" "$PR" 2>/dev/null)"
  [ -n "$rec" ] || rec="$(verdict_record_path "$OUT_DIR" "$REVIEW_SLUG" "$PR")"
  sec="$(verdict_record_path "$OUT_DIR/codex" "$REVIEW_SLUG" "$PR")"
  # Only a held approval is demoted. A receipt or a second approval that lifted
  # the hold means the PR is not held, and its approval stands.
  risk_hold "$sha" && return 0
  out="$(python3 - "$rec" "$sec" "$sha" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" <<'PY'
import json, os, sys
rec, sec, sha, ts = sys.argv[1:5]
try:
    d = json.load(open(rec))
except (OSError, ValueError):
    sys.exit(0)
if not (isinstance(d, dict) and d.get("head_sha") == sha and d.get("usable") is True
        and d.get("verdict") in ("APPROVE", "APPROVE WITH NITS")):
    sys.exit(0)
try:
    s = json.load(open(sec))
except (OSError, ValueError):
    s = {}
s = s if isinstance(s, dict) else {}
at_head = s.get("head_sha") == sha and s.get("usable") is True
new = s.get("verdict") if at_head and s.get("verdict") in ("REQUEST CHANGES", "BLOCK") else ""
d["primary_verdict"], d["primary_review"] = d.get("verdict"), d.get("review")
d["verdict"] = d["stated"] = d["derived"] = new
if new:
    d["review"] = s.get("review") or d.get("review")
d["verdict_from"] = "second-seat"
d["demoted_at"] = ts
tmp = rec + ".demote.tmp"
json.dump(d, open(tmp, "w"), indent=2)
os.replace(tmp, rec)
print(new or "none")
PY
)"
  [ -n "$out" ] || return 0
  local state="failure" desc
  desc="risk hold: second seat said $out at this head; rework from its findings"
  if [ "$out" = none ] && [ "$why" = dead ]; then
    # Failure, not pending: review-redrive.py offers a failing slot with a verdict-less
    # record for one re-review, and stall-sweep.py's idle close applies.
    desc="risk hold: second seat started twice and gave no verdict at this head"
  elif [ "$out" = none ]; then
    state="pending"
    desc="risk hold: second seat gave no verdict at this head (refused or capped); cap-ladder.py takes this PR"
  fi
  echo "  risk demote on ${sha:0:12}: gating record now '${out/none/}' (was an approval held for a second signal)"
  local err rc=0
  err="$(reviewer_status_run gh api -X POST "repos/$STATUS_REPO_PATH/statuses/$sha" \
          -f "state=$state" -f context=kipi/reviewer-approved \
          -f "description=$(printf '%.140s' "$desc")" 2>&1 >/dev/null)" || rc=$?
  if [ "$rc" = 0 ]; then
    echo "  commit status posted: kipi/reviewer-approved=$state on $sha (second seat)"
  else
    echo "  WARN: gating record demoted but kipi/reviewer-approved not posted on $sha: $err" >&2
  fi
}
