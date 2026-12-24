#!/usr/bin/env bash
# ASK-6245: a tiny change gets kipi/reviewer-approved from a light check (size S by
# change-size.py, no explicit review-tier.py trigger, CI green), not a model review.
# Founder 2026-12-02: "File it, don't do a full review on a tiny change."
#
# Both directions, plus the edges that make it a gate and not a bypass:
#   - small diff, CI green      -> light approval, no model, status says "light lane"
#   - large diff                -> full review (negative self-test of the lane)
#   - small diff to a loop-critical script -> full review
#   - small diff, CI red        -> no approval, no model
#   - KIPI_REVIEW_LIGHT=0       -> full review
#
# The real pr-review-agent.sh, change-size.py and review-tier.py are copied into a
# fixture repo; gh and claude are stubs; HOME is a tmp dir. Nothing live is touched.
set -uo pipefail
# This suite stubs `claude` as the runner, so it asks for the Claude seat out loud;
# without it the build and review route (RULE-2026-12-19-ROUTE, ASK-7393) would send
# the run to fleet-run.sh and Bedrock. model_route.py reads this.
export KIPI_ROUTE_SEAT=claude
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SRC="$ROOT/q-system/.q-system/scripts"

PASS=0; FAILS=0
ok()  { PASS=$((PASS + 1)); echo "  ok: $1"; }
bad() { FAILS=$((FAILS + 1)); echo "  FAIL: $1"; }
REAL_GIT="$(command -v git)"
G() { git -c user.email=t@t.t -c user.name=t "$@"; }

W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
unset KIPI_TARGET_REPO KIPI_REVIEW_ENGINE KIPI_REVIEW_LIGHT 2>/dev/null || true
STUB="$W/bin"; mkdir -p "$STUB"

# The home repo carries the control code; the target is the repo under review.
mkdir -p "$W/skel/q-system/.q-system/scripts"
for f in pr-review-agent.sh pr-verdict-lib.sh repo-slug-lib.sh env-failure-lib.sh \
         reviewer-token-lib.sh review-lean-lib.sh change-size.py review-tier.py skeleton_bytes.py review-risk-lib.sh; do
  cp "$SRC/$f" "$W/skel/q-system/.q-system/scripts/" || { echo "FAIL: missing $f"; exit 1; }
done
cp "$ROOT/kipi-update-shipped-blobs.py" "$W/skel/"
git init -q "$W/skel"; G -C "$W/skel" add -A; G -C "$W/skel" commit -q -m control
AGENT="$W/skel/q-system/.q-system/scripts/pr-review-agent.sh"

# mk_target <name> <file> <content-generator-lines>: a repo whose origin/main is the base
# and whose HEAD is one commit carrying the change, like a PR branch.
mk_target() {
  local d="$W/$1"
  git init -q --bare "$W/origin-$1.git"
  git init -q "$d"
  git -C "$d" config "url.$W/origin-.insteadOf" "https://github.com/assafkip/"
  mkdir -p "$d/app" "$(dirname "$d/$2")"
  printf 'def answer():\n    return 41\n' > "$d/app/tool.py"
  [ -f "$d/$2" ] || printf '# base\n' > "$d/$2"
  G -C "$d" add -A; G -C "$d" commit -q -m base; git -C "$d" branch -M main
  git -C "$d" remote add origin "https://github.com/assafkip/$1.git"
  git -C "$d" push -q -u origin main
  python3 -c "import sys; print(''.join(f'X{i} = {i}\n' for i in range(int(sys.argv[2]))), end='')" x "$3" >> "$d/$2"
  G -C "$d" commit -q -am "the change (ASK-1)"
  git -C "$d" rev-parse HEAD
}

# gh stub: one fixture's answers, chosen by $FX (target dir) and $CI (checks JSON).
cat > "$STUB/gh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "\$FX/gh.log"
case "\$*" in
  *"pr view"*"headRefName,body"*) printf 'sana/ask-1\n\n' ;;
  *"pr view"*"isCrossRepository,baseRefName"*) printf '%s\n' "\${CARRY:-sana/ask-1 false main}" ;;
  *"pr view"*"headRefOid"*)       printf '%s\t%s\n' "\$("$REAL_GIT" -C "\$FX" rev-parse HEAD)" "the change (ASK-1)" ;;
  *"pr view"*"baseRefName"*)      echo "\${BASEREF:-main}" ;;
  # GitHub lists no files for a PR of over 300: HTTP 406, which is what a sync carry gets.
  *"pr diff"*"--name-only"*)      case "\${CARRY:-}\${NOFILES:-}" in kipi-sync/*|1) echo "HTTP 406" >&2; exit 1 ;; esac
                                  "$REAL_GIT" -C "\$FX" diff --name-only origin/main...HEAD ;;
  *"pr diff"*)                    "$REAL_GIT" -C "\$FX" diff origin/main...HEAD ;;
  # Real gh exits 8 while a check is pending and 1 when one fails (PR #1175 round 1).
  # Real gh, a head with no check: this sentence on stderr, nothing on stdout, exit 1 (ASK-7945).
  *"pr checks"*) case "\$CI" in NONE) echo "no checks reported on the 'x' branch" >&2; exit 1 ;; DOWN) echo "HTTP 502: Bad Gateway" >&2; exit 1 ;; esac
                                  printf '%s\n' "\$CI"; case "\$CI" in *'"fail"'*) exit 1 ;; *'"pending"'*) exit 8 ;; esac ;;
  *"api"*"statuses"*)             echo '{}' ;;
  # GitHub's own list of a PR's files: both names of a rename (previous_filename).
  *"api"*"/pulls/"*"/files"*)     [ -z "\${NOFILES:-}" ] || exit 1; "$REAL_GIT" -C "\$FX" diff --name-only --no-renames origin/main...HEAD ;;
  *"pr comment"*)                 echo "https://github.com/assafkip/x/pull/1#issuecomment-1" ;;
  *"api"*)                        echo '{}' ;;
esac
exit 0
EOF
cat > "$STUB/claude" <<EOF
#!/usr/bin/env bash
: > "\$FX/model-ran"
echo "VERDICT: APPROVE"
EOF
chmod +x "$STUB/gh" "$STUB/claude"
export PATH="$STUB:$PATH"

GREEN='[{"name":"validate","bucket":"pass"},{"name":"reviewer-floor","bucket":"pass"},{"name":"kipi/reviewer-approved","bucket":"fail"}]'
RED='[{"name":"validate","bucket":"fail"}]'

run() {  # run <target> <ci-json> [env...] -> output in <target>/run.out
  local n="$1" t="$W/$1" ci="$2"; shift 2
  : > "$t/gh.log"; rm -f "$t/model-ran"
  ( cd "$t" && env FX="$t" CI="$ci" HOME="$W/home-$n" KIPI_STATE_DIR="$W/state-$n" \
      KIPI_NOTIFY=/usr/bin/true KIPI_REVIEW_LIGHT_POLL=1 KIPI_REVIEW_LIGHT_CI_WAIT=5 "$@" \
      bash "$AGENT" 1 --issue ASK-1 --post --engine claude --repo "$t" ) > "$t/run.out" 2>&1
  echo $? > "$t/rc"
}
light_status() { grep -E 'statuses/.*state=success.*description=light lane' "$1/gh.log"; }

# --- 1. small diff, CI green: light approval -------------------------------------
mk_target small app/tool.py 3 >/dev/null
run small "$GREEN"
T="$W/small"
if light_status "$T" >/dev/null && [ ! -f "$T/model-ran" ] && [ "$(cat "$T/rc")" = 0 ]; then
  ok "small diff + CI green: light approval posted, no model run"
else
  bad "small diff did not get a light approval (rc=$(cat "$T/rc"), model ran: $([ -f "$T/model-ran" ] && echo yes || echo no)):
$(tail -8 "$T/run.out")"
fi
rec="$(ls "$W"/home-small/.config/kipi/pr-reviews/*pr-1.verdict.json 2>/dev/null | head -1)"
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["light"] is True and d["verdict"]=="APPROVE" and d["usable"] is True' "$rec" 2>/dev/null \
  && ok "the verdict record is APPROVE, usable, marked light" || bad "no light verdict record (found: ${rec:-none})"

# --- 2. NEGATIVE: a large diff gets the full review --------------------------------
mk_target large app/tool.py 60 >/dev/null
run large "$GREEN"
T="$W/large"
if ! light_status "$T" >/dev/null && grep -q 'full review: not light (size tier' "$T/run.out"; then
  ok "large diff: full review, no light status"
else
  bad "a 60-line diff took the light lane:
$(grep -E 'light|full review' "$T/run.out" | head -5)"
fi

# --- 3. a small diff to a loop-critical script still gets the full review ----------
mk_target loop q-system/.q-system/scripts/linear-worker.sh 2 >/dev/null
run loop "$GREEN"
T="$W/loop"
if ! light_status "$T" >/dev/null && grep -q 'full review: not light (review-tier.py' "$T/run.out"; then
  ok "small diff to linear-worker.sh: full review (explicit review-tier trigger)"
else
  bad "a loop-critical script took the light lane:
$(grep -E 'light|full review' "$T/run.out" | head -5)"
fi

# --- 4. small diff, CI red: no approval, no model ---------------------------------
mk_target red app/tool.py 3 >/dev/null
run red "$RED"
T="$W/red"
if ! grep -q 'state=success' "$T/gh.log" && [ ! -f "$T/model-ran" ] && [ "$(cat "$T/rc")" != 0 ] \
   && grep -q 'CI is red' "$T/run.out"; then
  ok "small diff + CI red: refused, no status, no model"
else
  bad "small diff with red CI was not refused (rc=$(cat "$T/rc")):
$(tail -5 "$T/run.out")"
fi

# --- 5. the switch: KIPI_REVIEW_LIGHT=0 means full review ---------------------------
mk_target off app/tool.py 3 >/dev/null
run off "$GREEN" KIPI_REVIEW_LIGHT=0
T="$W/off"
if ! light_status "$T" >/dev/null && grep -q 'full review: not light (KIPI_REVIEW_LIGHT=0)' "$T/run.out"; then
  ok "KIPI_REVIEW_LIGHT=0: full review"
else
  bad "KIPI_REVIEW_LIGHT=0 still took the light lane"
fi

# --- 6. an earlier REQUEST CHANGES is answered by a review, not the light lane ------
mk_target prior app/tool.py 3 >/dev/null
mkdir -p "$W/home-prior/.config/kipi/pr-reviews"
printf '{"verdict":"REQUEST CHANGES","pr":1,"usable":true}\n' \
  > "$W/home-prior/.config/kipi/pr-reviews/assafkip_prior__pr-1.verdict.json"
run prior "$GREEN"
T="$W/prior"
if ! light_status "$T" >/dev/null && grep -q 'full review: not light (the last review said REQUEST CHANGES' "$T/run.out"; then
  ok "a PR whose last review asked for changes gets the full review"
else
  bad "a PR with an open REQUEST CHANGES took the light lane:
$(grep -E 'light|full review' "$T/run.out" | head -5)"
fi

# --- 7. a skeleton-sync carry is graded on its bytes (ASK-7575) ---------------------
# consulting #1086: 673 files, all kipi-system's own, got a model review that asked for a
# change to skeleton code. 40 app lines here, so only the carry lane can make these light.
carry() {  # carry <name> <file> <where the skeleton gets its copy: same|none> [env...]
  local n="$1" f="$2" sk="$3"; shift 3
  mk_target "$n" "$f" 40 >/dev/null
  if [ "$sk" = same ]; then
    mkdir -p "$(dirname "$W/skel/$f")"
    git -C "$W/$n" show origin/main:"$f" > "$W/skel/$f"; G -C "$W/skel" add -A; G -C "$W/skel" commit -q -m "v1 $n"
    cp "$W/$n/$f" "$W/skel/$f"; G -C "$W/skel" add -A; G -C "$W/skel" commit -q -m "v2 $n"
  fi
  run "$n" "$GREEN" "$@"
}
carry cexact plugins/a/x.py same CARRY="kipi-sync/main false main"
T="$W/cexact"
if light_status "$T" >/dev/null && [ ! -f "$T/model-ran" ] && grep -q 'light lane: sync carry, 1 file(s) identical to kipi-system main' "$T/run.out"; then
  ok "a carry of the skeleton's own bytes: approved without a model"
  grep -q 'risk: normal, sync carry, 1 file(s) identical' "$T/run.out" && ok "and it passes the risk check, though GitHub lists no files" \
    || bad "the risk check did not take the carry's proof: $(grep risk "$T/run.out" | head -3)"
else
  bad "an exact carry did not take the carry lane: $(grep -E 'light|full review' "$T/run.out" | head -3)"
fi
# cap-ladder.py's sweep: --gate-only, from a checkout that never saw this PR's head (PR #1634 round 2).
git -C "$T" push -q origin HEAD:refs/pull/1/head
git clone -q --no-local "$W/origin-cexact.git" "$W/sweep"
git -C "$W/sweep" config "url.$W/origin-.insteadOf" "https://github.com/assafkip/"
git -C "$W/sweep" remote set-url origin https://github.com/assafkip/cexact.git
sweep() {  # sweep -> the state posted on the recorded head; started in the skeleton, as cap-ladder.py is
  : > "$T/gh.log"
  ( cd "$W/skel" && env FX="$T" CI="$GREEN" CARRY="kipi-sync/main false main" HOME="$W/home-cexact" \
      KIPI_STATE_DIR="$W/state-cexact" KIPI_NOTIFY=/usr/bin/true \
      bash "$AGENT" 1 --issue ASK-1 --post --gate-only --repo "$W/sweep" ) > "$W/sweep.out" 2>&1
  grep -o "statuses/$(git -C "$T" rev-parse HEAD).*state=[a-z]*" "$T/gh.log" | grep -o '[a-z]*$' | tail -1
}
if [ "$(sweep)" = success ]; then
  ok "the sweep's --gate-only passes the same carry"
else
  bad "--gate-only held an exact carry: $(grep -iE 'risk|gate|error' "$W/sweep.out" | head -4)"
fi
# The PR moved between: the recorded head's files still arrive, as the new head's parent.
git -C "$T" push -q origin "$(G -C "$T" commit-tree -p HEAD -m moved 'HEAD^{tree}'):refs/pull/1/head"
got="$(sweep)"
[ "$got" = pending ] && grep -q 'risk hold' "$W/sweep.out" && ok "a PR that moved after its head was read stays held" \
  || bad "a moved PR was answered '$got': $(grep -iE 'risk|gate|error' "$W/sweep.out" | head -4)"
# The real risk_hold, GitHub listing no files: only the proof for this very head lets it pass.
risk_says() {  # risk_says <carry_lane_why's answer> <sha asked about>
  ( . "$SRC/repo-slug-lib.sh"; . "$SRC/review-risk-lib.sh"
    SCRIPT_DIR="$SRC" OUT_DIR="$W/no-records" REVIEW_SLUG=assafkip/x PR=1 HEAD_SHA=aaaa KIPI_GH_REPO_ARGS=""
    why="$1"; carry_lane_why() { echo "$why"; }
    export FX="$T" CARRY="kipi-sync/main false main"
    risk_hold "$2" >/dev/null 2>&1 && echo pass || echo hold )
}
carry cforeign plugins/b/x.py none CARRY="kipi-sync/main false main"
T="$W/cforeign"
if ! light_status "$T" >/dev/null && grep -q 'full review: not light (a carry, but' "$T/run.out"; then
  ok "a kipi-sync branch with bytes the skeleton never held: full review"
else
  bad "a carry of unknown bytes was approved without a model: $(grep -E 'light|full review' "$T/run.out" | head -3)"
fi
got="$(risk_says "LIGHT:sync carry, 1 file(s)" aaaa) $(risk_says "a carry, but 1 file is not the skeleton's" aaaa) $(risk_says "LIGHT:sync carry, 1 file(s)" bbbb)"
[ "$got" = "pass hold hold" ] && ok "the risk check holds unknown bytes, and a proof for another head" || bad "the risk check answered: $got"
carry cfork plugins/c/x.py same CARRY="kipi-sync/main true main"
T="$W/cfork"
if ! light_status "$T" >/dev/null && grep -q 'full review: not light (size tier' "$T/run.out"; then
  ok "a fork's kipi-sync branch gets no carry lane"
else
  bad "a fork took the carry lane: $(grep -E 'light|full review' "$T/run.out" | head -3)"
fi
mkdir -p "$W/home-cprior/.config/kipi/pr-reviews"
printf '{"verdict":"REQUEST CHANGES","pr":1,"usable":true}\n' \
  > "$W/home-cprior/.config/kipi/pr-reviews/assafkip_cprior__pr-1.verdict.json"
carry cprior plugins/d/x.py same CARRY="kipi-sync/main false main"
T="$W/cprior"
if ! light_status "$T" >/dev/null && grep -q 'the last review said REQUEST CHANGES' "$T/run.out"; then
  ok "an exact carry with an open REQUEST CHANGES still gets the full review"
else
  bad "the carry lane cleared an open REQUEST CHANGES: $(grep -E 'light|full review' "$T/run.out" | head -3)"
fi

# --- 8. a repo with no checks at all (ASK-7945) -------------------------------------
# An instance's carry waited 30 minutes an hour, all night, for a check that could not come.
carry cnone plugins/e/x.py same CARRY="kipi-sync/main false main" CI=NONE
T="$W/cnone"
if light_status "$T" | grep -q 'no checks in this repo' && [ ! -f "$T/model-ran" ] && [ "$(cat "$T/rc")" = 0 ]; then
  ok "an exact carry in a repo with no checks: approved, and the status says so"
else
  bad "a carry in a repo with no checks: rc $(cat "$T/rc"), $(grep -E 'light|full review' "$T/run.out" | head -3)"
fi
mk_target snone app/small.py 3 >/dev/null
run snone NONE
T="$W/snone"
if ! light_status "$T" >/dev/null && grep -q 'full review: not light (this repo has no checks' "$T/run.out"; then
  ok "a small change in a repo with no checks: full review"
else
  bad "a small change in a repo with no checks got no full review: $(grep -E 'light|full review' "$T/run.out" | head -3)"
fi
carry cdown plugins/f/x.py same CARRY="kipi-sync/main false main" CI=DOWN
T="$W/cdown"
if ! light_status "$T" >/dev/null && [ "$(cat "$T/rc")" = 9 ]; then
  ok "GitHub did not answer: no approval, exit 9"
else
  bad "a gh error was read as a repo with no checks: rc $(cat "$T/rc")"
fi
carry cwf .github/workflows/x.yml same CARRY="kipi-sync/main false main" CI=NONE
T="$W/cwf"
if ! light_status "$T" >/dev/null && [ "$(cat "$T/rc")" = 9 ]; then
  ok "no check yet in a repo that has a workflow: still waits, exit 9"
else
  bad "a repo with a workflow was read as having no checks: rc $(cat "$T/rc")"
fi
# --- ASK-7405: a project's PR that changes a file the sync owns is refused ------------
# A sync-owned path, bytes kipi-system never held. 3 lines on purpose: the light lane would
# have approved it. The model stub would approve it too, so only the refusal can say no.
SH=q-system/.q-system/scripts/shared.py
mkdir -p "$W/skel/$(dirname $SH)"; printf '# base\n' > "$W/skel/$SH"
G -C "$W/skel" add -A; G -C "$W/skel" commit -q -m "ship shared.py"
refusal() { grep -E "statuses/.*state=failure.*description=.*REQUEST CHANGES" "$1/gh.log"; }
mk_target rshared "$SH" 3 >/dev/null
run rshared "$GREEN"
T="$W/rshared"; REV="$(ls "$W"/home-rshared/.config/kipi/pr-reviews/*pr-1-*.md 2>/dev/null | head -1)"
if refusal "$T" >/dev/null && [ ! -f "$T/model-ran" ] && grep -q "^major|$SH is .*|$SH:1$" "${REV:-/dev/null}"; then
  ok "a small edit to a shared file: REQUEST CHANGES that names the file, no model, no light approval"
else
  bad "a project PR on a shared file was not refused (rc=$(cat "$T/rc"), review: ${REV:-none}): $(tail -6 "$T/run.out")"
fi
# Round 2, after a commit elsewhere: the file is still in the PR but outside the new commits.
printf 'Y = 1\n' >> "$T/app/tool.py"; G -C "$T" commit -q -am "another commit (ASK-1)"
run rshared "$GREEN"
if refusal "$T" >/dev/null && ! grep -q 'state=success' "$T/gh.log"; then
  ok "round 2 with the shared file outside the newest commits: still refused"
else
  bad "round 2 lost the refusal: $(tail -6 "$T/run.out")"
fi
# The same head again: the recorded refusal is posted again and no round is spent.
N="$(ls "$W"/home-rshared/.config/kipi/pr-reviews/*pr-1-*.md | wc -l)"
run rshared "$GREEN"
if refusal "$T" >/dev/null && [ "$(ls "$W"/home-rshared/.config/kipi/pr-reviews/*pr-1-*.md | wc -l)" = "$N" ]; then
  ok "a second run on the refused head: the same answer, no new review file"
else
  bad "a second run on the refused head: $(tail -4 "$T/run.out")"
fi
# An approval recorded for this head before the check existed is not posted again (PR 1701 round 1).
mk_target rreuse "$SH" 3 >/dev/null
T="$W/rreuse"; run rreuse "$GREEN" KIPI_REVIEW_LIGHT=0
REC="$(ls "$W"/home-rreuse/.config/kipi/pr-reviews/*pr-1.verdict.json)"
python3 - "$REC" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
d.update(verdict="APPROVE", usable=True, degraded=False, reviewed_by="opus")
json.dump(d, open(sys.argv[1], "w"))
PY
run rreuse "$GREEN" KIPI_REVIEW_LIGHT=0
if refusal "$T" >/dev/null && ! grep -q 'state=success' "$T/gh.log"; then
  ok "an approval recorded for this head earlier: refused, not posted again"
else
  bad "a recorded approval skipped the check: $(tail -4 "$T/run.out")"
fi
# A shared file moved out of the sync's folders: the PR's list by name shows only the new name.
mk_target rmoved "$SH" 3 >/dev/null
T="$W/rmoved"; mkdir -p "$T/docs"
printf '# base\n' > "$T/$SH"; G -C "$T" mv "$SH" docs/moved.md; G -C "$T" commit -q -am "move it (ASK-1)"
run rmoved "$GREEN"; cp "$T/gh.log" "$T/gh1.log"
run rmoved "$GREEN" NOFILES=1 BASEREF=nosuch
if grep -q 'state=failure' "$T/gh1.log" && refusal "$T" >/dev/null; then
  ok "a shared file renamed away: refused, from GitHub's list and from the diff"
else
  bad "a rename hid the shared file: $(tail -4 "$T/run.out")"
fi
# git cannot answer: no status, exit 9, never an approval.
mk_target rnoanswer "$SH" 3 >/dev/null
mv "$W/skel/kipi-update-shipped-blobs.py" "$W/blobs.away"
run rnoanswer "$GREEN"
mv "$W/blobs.away" "$W/skel/kipi-update-shipped-blobs.py"
T="$W/rnoanswer"
if [ "$(cat "$T/rc")" = 9 ] && ! grep -q 'statuses/' "$T/gh.log"; then
  ok "no answer about the shared files: exit 9, no status"
else
  bad "no answer was read as nothing found (rc=$(cat "$T/rc")): $(tail -4 "$T/run.out")"
fi
# The checker crashes (Python exits 1): no answer either.
mk_target rcrash "$SH" 3 >/dev/null
SB="$W/skel/q-system/.q-system/scripts/skeleton_bytes.py"
cp "$SB" "$W/sb.good"; printf 'raise KeyError("x")\n' > "$SB"
run rcrash "$GREEN"
cp "$W/sb.good" "$SB"
# No file list from GitHub (always so above 300 files): git's own list against the base. In
# round 3 that base is unknown too: the reviewer then reads the whole PR, and so does this.
mk_target rnofiles "$SH" 3 >/dev/null
T="$W/rnofiles"
for r in 1 2 3; do
  b=main; [ "$r" = 3 ] && b=nosuch
  run rnofiles "$GREEN" NOFILES=1 BASEREF="$b"
  if refusal "$T" >/dev/null; then ok "no file list in round $r: refused from git's own list"
  else bad "round $r without a file list let the shared file through: $(tail -4 "$T/run.out")"; fi
  printf 'Y = 1\n' >> "$T/app/tool.py"; G -C "$T" commit -q -am "commit $r (ASK-1)"
done
for n in rcrash; do
  if [ "$(cat "$W/$n/rc")" = 9 ] && ! grep -q 'statuses/' "$W/$n/gh.log"; then ok "$n: exit 9, no status"
  else bad "$n was read as nothing found (rc=$(cat "$W/$n/rc")): $(tail -4 "$W/$n/run.out")"; fi
done
# A file only the project has stays on the normal road.
mk_target rown q-system/.q-system/scripts/ours.py 3 >/dev/null
run rown "$GREEN"
if light_status "$W/rown" >/dev/null; then ok "a file only the project has: the light lane as before"
else bad "a project-only file was held: $(tail -6 "$W/rown/run.out")"; fi

echo "PASS: $PASS  FAIL: $FAILS"
[ "$FAILS" -eq 0 ]
