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
#                       DIFFERENT seat than the one that approved, in its own
#                       session; restarted once by a later evaluation if it died.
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

# risk_carry_ok <sha>  -> 0 when an approval may move to <sha> without a read. A HIGH change needs
#                     the approval of both readers for that: a reader who still owes an answer
#                     would give it on a head whose record names another one, and promote, demote
#                     and the sweep would all drop it (PR 1686, 2026-12-24). A live check receipt
#                     lifts the hold but does not count here: the second reader may still run.
risk_carry_ok() {
  [ "${STATUS_CONTEXT:-}" != "kipi/reviewer-approved" ] || KIPI_LIVE_RECEIPTS=/dev/null risk_hold "$1"
}

# risk_seat_carried_from <sha>
# Prints the head of the second seat's own record when its approval carries to <sha>, by the rules
# the first seat's approval carries by, else nothing. Without it the hold came back on every close:
# PR 1595 and PR 1667 each paid a second full read for a merge of main and one closed order.
risk_seat_carried_from() {
  local sha="$1" head
  command -v approval_carry_paths >/dev/null || return 0
  head="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("head_sha") or "")' \
            "$(verdict_record_path "$OUT_DIR/codex" "$REVIEW_SLUG" "$PR")" 2>/dev/null)" || return 0
  [ -n "$head" ] && [ "$head" != "$sha" ] || return 0
  [ "$(approval_carry_paths "${REVIEW_REPO:-}" "${_cr_base_ref:-}" "$head" "$sha")" != "carry" ] || printf '%s\n' "$head"
}

# THE CARRY LANE (ASK-7575). A kipi-sync/ PR copies files kipi-update.sh took from
# kipi-system's main, where each one was already reviewed. A second review in the instance
# cannot end well: consulting #1086 was 673 files, all identical to one kipi-system commit,
# and the review asked for a change to skeleton code that a carry PR may not edit.
# So the question for a carry is whether the bytes are the skeleton's, and skeleton_bytes.py
# answers it from git: every changed file equal to ONE commit of kipi-system's origin/main,
# and none of them put over an instance's own edit. Anything else gets the model review.
# Same repo only, CI green. .claude/settings.json is the updater's merge, and it is redone.
# HERE, AND WITH ITS OWN FETCH: risk_hold also runs for --gate-only, a carried approval and
# the cap, before the reviewer has a review tree or the PR's head. The proof was missing
# there, so cap-ladder.py's sweep went on holding every exact carry (PR #1634 round 2).
carry_meta() {   # <branch> <isCrossRepository> <base>, empty when gh failed
  gh pr view "$PR" $KIPI_GH_REPO_ARGS --json headRefName,isCrossRepository,baseRefName \
    -q '.headRefName + " " + (.isCrossRepository|tostring) + " " + .baseRefName' 2>/dev/null || true
}
is_carry() {   # is_carry <carry_meta>
  case "$1" in kipi-sync/*" false "*) return 0 ;; *) return 1 ;; esac
}
carry_lane_why() {   # prints LIGHT:<note> when the carry is exact, else the reason
  local meta base out root="${REVIEW_ROOT:-$REVIEW_REPO}"
  meta="$(carry_meta)"
  is_carry "$meta" || { echo "not a carry"; return; }
  if [ -z "${REVIEW_ROOT:-}" ] && [ "${KIPI_REVIEW_LOCAL_DIFF_NO_FETCH:-0}" != 1 ]; then
    # The PR's head first: rev-parse FETCH_HEAD reads the first line. A PR that moved after
    # this run read its head is another PR, though the old head's files are here too.
    git -C "$root" fetch -q origin "refs/pull/$PR/head" "${meta##* }" 2>/dev/null \
      || { echo "a carry, but its head and origin/${meta##* } could not be fetched"; return; }
    [ "$(git -C "$root" rev-parse FETCH_HEAD 2>/dev/null)" = "$HEAD_SHA" ] \
      || { echo "a carry, but its head moved on from ${HEAD_SHA:0:12}"; return; }
  fi
  base="$(git -C "$root" rev-parse --verify --quiet "refs/remotes/origin/${meta##* }^{commit}" 2>/dev/null || true)"
  [ -n "$base" ] || { echo "a carry, but no origin/${meta##* } in the review tree"; return; }
  if out="$(python3 "$SCRIPT_DIR/skeleton_bytes.py" carry-ok --repo "$root" --base "$base" --head "$HEAD_SHA" 2>&1)"; then
    echo "LIGHT:sync carry, $out"
  else
    echo "a carry, but ${out:-skeleton_bytes.py gave no answer}"
  fi
}

risk_hold() {
  RISK_HOLD=""
  local sha="$1" tier="$SCRIPT_DIR/review-tier.py" paths out rc=0
  # A fixture that copies only some libs has no classifier. Production ships both
  # files in the same skeleton sync, so this branch is the test world only.
  [ -f "$tier" ] || { echo "  WARN: review-tier.py missing; no risk check" >&2; return 0; }
  # Every file of the PR is one kipi-system main commit's own, and none replaces an edit of
  # the project: that code passed this check there. Without this a sync PR never landed: it
  # has over 300 files, GitHub refuses to list them (HTTP 406), and no list reads as HIGH
  # (ASK-7405, 2026-12-23: 11 sync PRs open).
  if [ "$sha" = "${HEAD_SHA:-}" ]; then
    out="$(carry_lane_why)"
    case "$out" in LIGHT:*) echo "  risk: normal, ${out#LIGHT:}"; return 0 ;; esac
  fi
  paths="$(mktemp "${TMPDIR:-/tmp}/risk-paths.XXXXXX")"
  _risk_paths > "$paths"
  out="$(python3 "$tier" --risk --paths-file "$paths" --sha "$sha" \
           --primary-record "$(verdict_record_path "$OUT_DIR" "$REVIEW_SLUG" "$PR")" \
           --second-record "$(verdict_record_path "$OUT_DIR/codex" "$REVIEW_SLUG" "$PR")" \
           --carried-from "$(risk_seat_carried_from "$sha")" \
           --receipts "${KIPI_LIVE_RECEIPTS:-$HOME/.config/kipi/chief-live-checks/receipts.jsonl}" \
           --issue "${ISSUE:-}" 2>&1)" || rc=$?
  rm -f "$paths"
  [ "$rc" = 0 ] && { echo "  risk: $out"; return 0; }
  RISK_HOLD="$(printf '%s' "$out" | tail -1 | cut -c1-90)"
  echo "  risk hold on ${sha:0:12}: $out"
  return 1
}

# risk_kick_second_seat <sha>
#
# WHY ITS OWN SESSION (setsid through python3; macOS has no setsid(1)): the seat
# is started from inside a launchd job (cap-ladder.py's delta review), and launchd
# kills the job's whole process group when the job exits. nohup only ignores
# SIGHUP. Measured 2026-12-21: on #1405 the seat started 03:00:49Z and the job
# ended 03:01:01Z; on #1416 the seat (pid 60088) started 04:05:57Z, the job ended
# 04:05:59Z. Neither wrote a record, and the old empty stamp refused a second
# start forever. Same scar as kipi-dispatch.sh's converge launch (2026-07-28).
#
# WHY NO WATCHER: a watcher is one more background process started the same way,
# so it dies the same way, and its own lifecycle (alive, gone, answered, counted)
# took 7 review rounds of new races on #1399 without converging. Instead every
# later evaluation of this head (a same-head re-post, a delta review, a redrive)
# re-reads the stamp: a dead seat with no answer is started once more, and after
# two dead starts the held approval is demoted with the reason "dead".
#
# The stamp is JSON {pid, starts, started_at}; an empty stamp from before this
# change reads as one dead start. Read, decide, start and write happen under one
# flock, so two evaluations at once cannot both start a seat.
risk_kick_second_seat() {
  [ "${REPLAY:-0}" = "1" ] && return 0
  local sha="$1" stamp seat="route" by acct_home
  stamp="${KIPI_STATE_DIR:-$HOME/.local/state/kipi}/risk-second-seat/${REVIEW_SLUG:-repo}__pr-$PR.$sha"
  # A different seat than the approver: both engines walk the same chain, so a
  # plain codex-engine run would ask the same model again.
  by="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("reviewed_by",""))' \
          "$(verdict_record_path "$OUT_DIR" "$REVIEW_SLUG" "$PR")" 2>/dev/null)"
  case "$by" in claude*|opus*|anthropic*) seat="route" ;; *) seat="claude" ;; esac
  # Never from a fixture world: a run whose HOME is not the account's home would
  # start a real paid review (same guard as kick_cap_ladder). A test that points
  # SCRIPT_DIR at a stub agent sets KIPI_RISK_SEAT_STUB_OK=1 to pass it. The
  # foreground kick below is the older test seam and cannot start a paid review.
  if [ -z "${KIPI_RISK_SECOND_SEAT_KICK:-}" ]; then
    acct_home="$(python3 -c 'import os,pwd; print(pwd.getpwuid(os.getuid()).pw_dir)' 2>/dev/null)"
    if [ "${KIPI_RISK_SEAT_STUB_OK:-0}" != 1 ]; then
      [ -n "$acct_home" ] && [ "$HOME" = "$acct_home" ] || return 0
    fi
  fi
  mkdir -p "$(dirname "$stamp")" || return 0
  local args=("$PR" --engine codex --post) out
  [ -n "${ISSUE:-}" ] && args+=(--issue "$ISSUE")
  [ -n "${TARGET_REPO_ARG:-}" ] && args+=(--repo "$TARGET_REPO_ARG")
  out="$(KIPI_ROUTE_SEAT="$seat" KIPI_REVIEW_SEAT="$seat" KIPI_CAP_LADDER_RUN="${KIPI_CAP_LADDER_RUN:-}" python3 - "$stamp" "$sha" \
           "$(verdict_record_path "$OUT_DIR/codex" "$REVIEW_SLUG" "$PR")" \
           "$SCRIPT_DIR" "$seat" "$by" "$PR" "${PR_CONTEXT_DIR:-}" \
           bash "$SCRIPT_DIR/pr-review-agent.sh" "${args[@]}" <<'PY'
import fcntl, importlib.util, json, os, subprocess, sys, time
stamp, sha, sec = sys.argv[1], sys.argv[2], sys.argv[3]
script_dir, seat, by, pr, context = sys.argv[4:9]
argv = sys.argv[9:]
MAX_STARTS = 2
lock = open(stamp + ".lock", "a")
fcntl.flock(lock, fcntl.LOCK_EX)
kick = os.environ.get("KIPI_RISK_SECOND_SEAT_KICK", "")
# The foreground test kick keeps its old one-start-per-sha contract, now under the same lock.
if kick and os.path.exists(stamp):
    print("stubbed"); sys.exit(0)
try:
    s = json.load(open(stamp)) if os.path.exists(stamp) else None
except ValueError:
    s = {}          # the pre-change empty stamp: one start, pid unknown, so dead
try:
    r = json.load(open(sec))
except (OSError, ValueError):
    r = {}
# A seat that answered is not started again. Its answer is said, so the caller can make
# a refusal stand on the gating record (PR 1428, see the case below).
if isinstance(r, dict) and r.get("head_sha") == sha and r.get("verdict"):
    v = str(r.get("verdict"))
    print("answered" if v.startswith("APPROVE") else "answered-refusal"); sys.exit(0)
def alive(pid):
    # A pid alone can be reused; it is the seat only if it still runs the agent.
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    ps = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True)
    return "pr-review-agent.sh" in ps.stdout
def another_model_up():
    # Read the same route and the same remembered outages as the reviewer. A bare model id is
    # the Claude seat. A generic route link for the first readers own model is not a second signal.
    if not by:
        return True
    router = os.path.join(script_dir, "model_route.py")
    tier_path = os.path.join(script_dir, "review-tier.py")
    if not os.path.isfile(router) or not os.path.isfile(tier_path):
        return True
    try:
        spec = importlib.util.spec_from_file_location("risk_second_seat_tier", tier_path)
        tier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tier)
        pick = [sys.executable, router, "pick", "--job", "review", "--seat", seat, "--not-model", by]
        if context:
            files = os.path.join(context, "pr.fork")
            if not os.path.isfile(files):
                files = os.path.join(context, "pr.files")
            if os.path.isfile(files):
                pick += ["--files-from", files]
            diff = os.path.join(context, "pr.diff")
            if os.path.isfile(diff):
                pick += ["--diff-from", diff]
        chosen = subprocess.run(pick, capture_output=True, text=True)
        candidates = [x for x in chosen.stdout.splitlines() if x.strip()]
        if chosen.returncode != 0 or not candidates:
            return True
        for candidate in candidates:
            if not tier.different_model(by, candidate):
                continue
            link = candidate if candidate.startswith(("codex:", "bedrock:", "claude:")) else "claude:seat"
            look = [sys.executable, router, "seat", "look", "--link", link]
            if link.startswith("codex:"):
                model = os.environ.get("CODEX_MODEL") or os.environ.get("KIPI_REVIEW_CODEX_MODEL", "gpt-6-astra")
                look += ["--model", model]
            health = subprocess.run(look, capture_output=True, text=True)
            if health.returncode == 0:
                return True
            if health.returncode != 77:
                return True
    except Exception:
        # A health reader must never become a new reason for a hold with no consumer.
        return True
    return False

starts = 0
if s is not None:
    s = s if isinstance(s, dict) else {}
    if alive(s.get("pid")):
        print(f"alive {s.get('pid')}"); sys.exit(0)
    # A stamp the launcher did not write is spent, never a fresh count (ASK-7787): a
    # hand-written {"starts": -50} with a dead pid got 4 starts in 4 evaluations.
    n = s.get("starts", 1)
    starts = n if type(n) is int and 0 <= n <= MAX_STARTS else MAX_STARTS
# Test seam: widens read-to-write so a test can prove the lock, not luck, serialises.
time.sleep(float(os.environ.get("KIPI_RISK_SEAT_DECIDE_DELAY", "0") or 0))
if starts >= MAX_STARTS:
    print(f"dead {starts}"); sys.exit(0)
if not another_model_up():
    # No stamp and no process: the next evaluation asks again, so a recovered model can read.
    print("waiting"); sys.exit(0)
if kick:
    open(stamp, "a").close()
    subprocess.run([kick, pr, sha], stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("stub-started"); sys.exit(0)
log = open(stamp + ".log", "ab", buffering=0)
log.write(f"\n===== seat start {starts + 1} {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} =====\n".encode())
# NO APOSTROPHE IN THIS PYTHON (ASK-7787): it is a heredoc inside a command substitution, and
# macOS /bin/bash 3.2, which launchd jobs run, counts quotes there. An odd count made the whole
# file a syntax error at the cap-ladder delta review of PR 1439, so risk_promote and every
# function after it were undefined. test-risk-seat-session.sh parses this file under /bin/bash.
# The environment of the seat (ASK-7787), two scars:
# - TMPDIR: the TMPDIR of the caller is its review-scratch run.X folder, which its cleanup
#   deletes when it exits. the seat of PR 1427 at 1b494733 then failed mktemp and read
#   "ERROR unclassifiable input". The seat makes its own scratch, so it inherits none.
# - KIPI_RISK_SEAT_SHA: names the head this start is for, so risk_seat_cap_pass lets
#   this one process past the review round cap (PR 1427: "REFUSING: ... already has
#   3 codex review round(s)" on the seat, so the HIGH gate had no exit at the cap).
env = {k: v for k, v in os.environ.items() if k != "TMPDIR"}
env["KIPI_RISK_SEAT_SHA"] = sha
p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, env=env)
tmp = stamp + ".tmp"
json.dump({"pid": p.pid, "starts": starts + 1,
           "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, open(tmp, "w"))
os.replace(tmp, stamp)
print(f"started {p.pid} {starts + 1}")
PY
)" || { echo "  WARN: second seat launcher failed for ${sha:0:12}: $out" >&2; return 0; }
  case "$out" in
    stubbed)  echo "  second seat already started for ${sha:0:12}" ;;
    stub-started) : ;;
    waiting)  echo "  second seat waits for a model other than ${by:-the first reader}; no start spent for ${sha:0:12}" ;;
    answered) echo "  second seat already answered ${sha:0:12}" ;;
    # THE SEAT'S REFUSAL STANDS AT ITS HEAD (ASK-7787). PR 1428 at 2616012f: the seat's
    # REQUEST CHANGES (07:13Z) demoted the gating record; after the ladder's raise the
    # primary's round 4 wrote APPROVE over it at the same head (07:46Z), and this branch
    # read "already answered" and did nothing, so the record said APPROVE and no script
    # moved the PR. Each verdict lives in its own writer's record: the seat's in
    # pr-reviews/codex/, the primary's in the gating record. risk_demote derives the
    # gating verdict from both again (the primary's goes to primary_verdict), and is a
    # no-op once it stands, so every evaluation of this head can call it.
    answered-refusal)
              echo "  second seat already answered ${sha:0:12} with a refusal; it stands on the gating record"
              risk_demote "$sha" ;;
    alive*)   echo "  second seat still running for ${sha:0:12} (pid ${out#alive })" ;;
    started*) set -- $out
              echo "  second seat started for ${sha:0:12} (seat=$seat, engine codex, pid $2, start $3 of 2, log $stamp.log)" ;;
    dead*)    echo "  second seat died ${out#dead } times on ${sha:0:12}; withdrawing the held approval"
              risk_demote "$sha" dead ;;
  esac
}

# risk_seat_cap_pass <sha> -> 0 when THIS process is the second seat risk_kick_second_seat
# started for <sha> and it may review once past the round cap.
#
# WHY A SEAT GOES PAST THE CAP (ASK-7787): the seat is the advisory engine, whose round
# count is its own directory. The ladder's population is capped PRs, so on PR 1427
# (2026-12-22, head 1b494733) the seat was refused at 3 codex rounds, the primary's
# approval was demoted to no verdict, and a ladder rung was spent on a PR whose only
# missing piece was the second model's read. The gate needs that read, nothing else.
#
# THE BOUND, ALL IN CODE: the head is the one the start named (KIPI_RISK_SEAT_SHA, set
# only in the launcher above); the stamp for this head names THIS pid, so a hand run
# with the variable set is refused; the stamp's starts is 1 or 2, the two-start rule;
# and the seat has no verdict at this head yet. So: one answered review per head, plus
# the one restart of a seat that died, and never a second answer.
risk_seat_cap_pass() {
  local sha="$1" stamp
  [ -n "$sha" ] && [ "${KIPI_RISK_SEAT_SHA:-}" = "$sha" ] || return 1
  stamp="${KIPI_STATE_DIR:-$HOME/.local/state/kipi}/risk-second-seat/${REVIEW_SLUG:-repo}__pr-$PR.$sha"
  python3 - "$stamp" "$$" "$sha" "$(verdict_record_path "$OUT_DIR/codex" "$REVIEW_SLUG" "$PR")" <<'PY'
import json, os, sys, time
stamp, me, sha, sec = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
# The launcher writes the stamp right after the start returns: wait for it, bounded.
end = time.time() + float(os.environ.get("KIPI_RISK_SEAT_PASS_WAIT", "15") or 15)
s = {}
while True:
    try:
        s = json.load(open(stamp))
    except (OSError, ValueError):
        s = {}
    if (isinstance(s, dict) and s.get("pid") == me) or time.time() >= end:
        break
    time.sleep(0.2)
if not (isinstance(s, dict) and type(s.get("pid")) is int and s.get("pid") == me):
    print("not the started seat"); sys.exit(1)
if not (type(s.get("starts")) is int and 1 <= s["starts"] <= 2):
    print(f"stamp starts {s.get('starts')!r} is outside 1..2"); sys.exit(1)
try:
    r = json.load(open(sec))
except (OSError, ValueError):
    r = {}
if isinstance(r, dict) and r.get("head_sha") == sha and r.get("verdict"):
    print("already answered"); sys.exit(1)
print(f"start {s['starts']} of 2")
PY
}

# _risk_seat_same_model <primary-record> <seat-record> <sha> -> 0 when the seat's record at <sha>
# is a usable approval whose model is the primary's (review-tier.py same_model, the gate's rule).
_risk_seat_same_model() {
  python3 - "$1" "$2" "$3" "$SCRIPT_DIR/review-tier.py" <<'PY'
import importlib.util, json, sys
prim, sec, sha, tier = sys.argv[1:5]
def load(p):
    try:
        d = json.load(open(p))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}
p, s = load(prim), load(sec)
if not (s.get("head_sha") == sha and s.get("usable") is True and str(s.get("verdict", "")).startswith("APPROVE")):
    sys.exit(1)
try:
    spec = importlib.util.spec_from_file_location("review_tier_seat", tier)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    same = m.same_model
except Exception:
    # No classifier: treat the seat as the same model. A second opinion is the
    # thing that must be proven, and a failed read proves nothing.
    sys.exit(0)
sys.exit(0 if same(s.get("reviewed_by"), p.get("reviewed_by")) else 1)
PY
}

risk_promote() {
  [ "${REPLAY:-0}" = "1" ] && return 0
  local sha="$1" rec v
  rec="$(verdict_record_path "$OUT_DIR" "$REVIEW_SLUG" "$PR")"
  [ -n "$sha" ] && [ "$(approved_head_from_record "$rec")" = "$sha" ] || return 0
  v="$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("verdict","") if d.get("usable") is True else "")' "$rec" 2>/dev/null)"
  case "$v" in APPROVE|"APPROVE WITH NITS") ;; *) return 0 ;; esac
  # A SEAT APPROVAL THAT IS NO SECOND SIGNAL HAS AN EXIT (ASK-7787, PR 1442 round 1, the seat's
  # major). When the seat's route ends on the primary's own model (Codex and Kimi out, an Opus
  # primary, the Opus stand-in for the seat), review-tier.py refuses it and nothing here moved:
  # the record kept APPROVE under a pending status that no script reads, where the cap
  # refusal before this change had demoted it and sent the PR to cap-ladder.py.
  # Only that case (PR 1442 round 2): the seat's record at this head is a usable approval by
  # the primary's own model. A hold that fails for any other reason (a receipt still to come,
  # an unusable or older seat record) is left as it was.
  if ! risk_hold "$sha"; then
    if _risk_seat_same_model "$rec" "$(verdict_record_path "$OUT_DIR/codex" "$REVIEW_SLUG" "$PR")" "$sha"; then
      risk_demote "$sha" same-model
    fi
    return 0
  fi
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

# _risk_seat_reading <sha> -> 0 while a start of the script's own seat still reads this head.
_risk_seat_reading() {
  local stamp="${KIPI_STATE_DIR:-$HOME/.local/state/kipi}/risk-second-seat/${REVIEW_SLUG:-repo}__pr-$PR.$1" pid
  pid="$(python3 -c 'import json,sys; print(int(json.load(open(sys.argv[1]))["pid"]))' "$stamp" 2>/dev/null)"
  [ -n "$pid" ] || return 1
  case "$(ps -o command= -p "$pid" 2>/dev/null)" in *pr-review-agent.sh*) return 0 ;; esac
  return 1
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
  # A start by hand refused at its cap is no answer while the script's own seat still reads
  # this head (PR 1861): that seat decides. The seat itself (KIPI_RISK_SEAT_SHA) still demotes.
  local reading=0
  [ "${KIPI_RISK_SEAT_SHA:-}" != "$sha" ] && _risk_seat_reading "$sha" && reading=1
  out="$(python3 - "$rec" "$sec" "$sha" "$(approved_head_from_record "$rec")" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$reading" <<'PY'
import json, os, sys
rec, sec, sha, approved, ts, reading = sys.argv[1:7]
try:
    d = json.load(open(rec))
except (OSError, ValueError):
    sys.exit(0)
if not (isinstance(d, dict) and approved == sha and d.get("usable") is True
        and d.get("verdict") in ("APPROVE", "APPROVE WITH NITS")):
    sys.exit(0)
try:
    s = json.load(open(sec))
except (OSError, ValueError):
    s = {}
s = s if isinstance(s, dict) else {}
at_head = s.get("head_sha") == sha and s.get("usable") is True
new = s.get("verdict") if at_head and s.get("verdict") in ("REQUEST CHANGES", "BLOCK") else ""
if not new and reading == "1":
    print("reading"); sys.exit(0)
d["primary_verdict"], d["primary_review"] = d.get("verdict"), d.get("review")
d["verdict"] = d["stated"] = d["derived"] = new
if new:
    d["review"] = s.get("review") or d.get("review")
d["verdict_from"] = "second-seat"
d["demoted_at"] = ts
d["head_sha"] = sha; d.pop("carried_head", None); d.pop("carried_head_of", None)
tmp = rec + ".demote.tmp"
json.dump(d, open(tmp, "w"), indent=2)
os.replace(tmp, rec)
print(new or "none")
PY
)"
  [ -n "$out" ] || return 0
  [ "$out" = reading ] && { echo "  approval of ${sha:0:12} kept: the second seat is still reading it"; return 0; }
  local state="failure" desc
  desc="risk hold: second seat said $out at this head; rework from its findings"
  if [ "$out" = none ]; then
    state="pending"
    desc="risk hold: second seat gave no verdict at this head (refused or capped); cap-ladder.py takes this PR"
    [ "$why" = dead ] && desc="risk hold: second seat died twice at this head with no verdict; cap-ladder.py takes this PR"
    [ "$why" = same-model ] && desc="risk hold: second seat approved as the primary's own model, no second signal; cap-ladder.py takes this PR"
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
