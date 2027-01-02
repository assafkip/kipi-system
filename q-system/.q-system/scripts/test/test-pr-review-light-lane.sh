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
         reviewer-token-lib.sh review-lean-lib.sh change-size.py capability_manifest.py review-tier.py skeleton_bytes.py review-risk-lib.sh review-rounds.py approved_waits.py ci-redrive.py; do
  cp "$SRC/$f" "$W/skel/q-system/.q-system/scripts/" || { echo "FAIL: missing $f"; exit 1; }
done
cp "$ROOT/kipi-update-shipped-blobs.py" "$W/skel/"
cp "$ROOT/q-system/.q-system/work-rules.json" "$W/skel/q-system/.q-system/"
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
  *"pr view"*"createdAt"*) [ ! -f "\$FX/pr.json" ] || cat "\$FX/pr.json" ;;
  *"pr view"*"headRefName,body"*) printf 'sana/ask-1\n\n' ;;
  *"pr view"*"isCrossRepository,baseRefName"*) printf '%s\n' "\${CARRY:-sana/ask-1 false main}" ;;
  *"pr view"*"headRefOid"*)       printf '%s\t%s\n' "\$("$REAL_GIT" -C "\$FX" rev-parse HEAD)" "the change (ASK-1)" ;;
  *"pr view"*"baseRefName"*)      case "\${BASE:-main}" in THIRD) echo >> "\$FX/asked"; [ \$((\$(wc -l < "\$FX/asked") % 3)) = 0 ] && echo main || exit 1 ;; *) echo "\${BASE:-main}" ;; esac ;;
  # GitHub lists no files for a PR of over 300: HTTP 406, which is what a sync carry gets.
  *"pr diff"*"--name-only"*)      case "\${CARRY:-}" in kipi-sync/*) echo "HTTP 406" >&2; exit 1 ;; esac
                                  "$REAL_GIT" -C "\$FX" diff --name-only origin/main...HEAD ;;
  *"pr diff"*)                    "$REAL_GIT" -C "\$FX" diff origin/main...HEAD ;;
  # Real gh exits 8 while a check is pending and 1 when one fails (PR #1175 round 1).
  # Real gh, a head with no check: this sentence on stderr, nothing on stdout, exit 1 (ASK-7945).
  *"pr checks"*) case "\$CI" in NONE) echo "no checks reported on the 'x' branch" >&2; exit 1 ;; DOWN) echo "HTTP 502: Bad Gateway" >&2; exit 1 ;; esac
                                  printf '%s\n' "\$CI"; case "\$CI" in *'"fail"'*) exit 1 ;; *'"pending"'*) exit 8 ;; esac ;;
  *"/statuses?per_page"*)         echo '[]' ;;   # GitHub's list of statuses, none yet
  *"api"*"statuses"*)             echo '{}' ;;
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

run() {  # run <target> <ci-json> [env...] -> output in <target>/run.out; ARGS replaces the arguments
  local n="$1" t="$W/$1" ci="$2"; shift 2
  : > "$t/gh.log"; rm -f "$t/model-ran"
  ( cd "$t" && env FX="$t" CI="$ci" HOME="$W/home-$n" KIPI_STATE_DIR="$W/state-$n" \
      KIPI_NOTIFY=/usr/bin/true KIPI_REVIEW_LIGHT_POLL=1 KIPI_REVIEW_LIGHT_CI_WAIT=5 "$@" \
      bash "$AGENT" 1 ${ARGS:---issue ASK-1 --post --engine claude} --repo "$t" ) > "$t/run.out" 2>&1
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

# --- 2b. a page change with its order in the branch: no model read (ASK-3829) ------
mk_target page site/a.html 60 >/dev/null
T="$W/page"; mkdir -p "$T/.prd-os/issues"
printf -- '---\nid: ASK-1\nrequired_checks:\n  - true\n---\n' > "$T/.prd-os/issues/ASK-1.md"
G -C "$T" add -A; G -C "$T" commit -q -m "Order opened (ASK-1)"
run page "$GREEN"
if light_status "$T" | grep -q 'kind page' && [ ! -f "$T/model-ran" ]; then
  ok "page change with its order: light, no model read"
else
  bad "a page change with its order did not go light:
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
  local n="$1" f="$2" sk="$3" to="${SK:-$2}"; shift 3
  mk_target "$n" "$f" "${LINES_N:-40}" >/dev/null
  if [ "$sk" = same ]; then
    mkdir -p "$(dirname "$W/skel/$to")"
    git -C "$W/$n" show origin/main:"$f" > "$W/skel/$to"; G -C "$W/skel" add -A; G -C "$W/skel" commit -q -m "v1 $n"
    cp "$W/$n/$f" "$W/skel/$to"; G -C "$W/skel" add -A; G -C "$W/skel" commit -q -m "v2 $n"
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
if light_status "$T" >/dev/null && [ ! -f "$T/model-ran" ] && grep -q 'light lane: sync carry, over an earlier REQUEST CHANGES, 1 file' "$T/run.out"; then
  ok "an exact carry goes light over an old refusal, and says so"
else
  bad "an old refusal sent an exact carry to a full review: $(grep -E 'light|full review' "$T/run.out" | head -3)"
fi
mkdir -p "$W/home-cblock/.config/kipi/pr-reviews"
printf '{"verdict":"BLOCK","pr":1,"usable":true}\n' \
  > "$W/home-cblock/.config/kipi/pr-reviews/assafkip_cblock__pr-1.verdict.json"
carry cblock plugins/g/x.py same CARRY="kipi-sync/main false main"
T="$W/cblock"
if ! light_status "$T" >/dev/null && grep -q 'the last review said BLOCK' "$T/run.out"; then
  ok "an exact carry with an open BLOCK still gets the full review"
else
  bad "the carry lane cleared an open BLOCK: $(grep -E 'light|full review' "$T/run.out" | head -3)"
fi

# At the round cap (ASK-3829): three model reads are used up.
capped() {  # capped <target> <verdict>
  local d="$W/home-$1/.config/kipi/pr-reviews" i; mkdir -p "$d"
  printf '{"verdict":"%s","pr":1,"usable":true}\n' "$2" > "$d/assafkip_$1__pr-1.verdict.json"
  for i in 1 2 3; do cp "$CAP_MD" "$d/assafkip_$1__pr-1-2026122${i}T000000Z.md"; done
}
CAP_MD="$W/cap-round.md"
printf 'VERDICT: REQUEST CHANGES\nFINDINGS:\nmajor|an old fault of the skeleton|plugins/x.py:1\nEND FINDINGS\n' > "$CAP_MD"
capped ccap "REQUEST CHANGES"
carry ccap plugins/j/x.py same CARRY="kipi-sync/main false main"; T="$W/ccap"
[ "$(cat "$T/rc")" = 14 ] && ok "at the cap, a head that cannot be fetched is refused" || bad "an unread head got past the cap"
git -C "$T" push -q origin HEAD:refs/pull/1/head
# The refusal as the reviewer writes it, on this same head: the run must not hand it out again.
printf '{"verdict":"REQUEST CHANGES","pr":1,"usable":true,"degraded":false,"reviewed_by":"opus","head_sha":"%s"}\n' \
  "$(git -C "$T" rev-parse HEAD)" > "$W/home-ccap/.config/kipi/pr-reviews/assafkip_ccap__pr-1.verdict.json"
run ccap "$GREEN" CARRY="kipi-sync/main false main"
light_status "$T" >/dev/null && [ ! -f "$T/model-ran" ] && grep -q 'past the cap without a model: 3 rounds' "$T/run.out" \
  && ok "an exact carry at the round cap: approved without a model" || bad "the cap held an exact carry: $(tail -3 "$T/run.out")"
for row in "ccapblock BLOCK same kipi-sync/main" "ccapown REQUEST#CHANGES none kipi-sync/main" "ccapwork REQUEST#CHANGES same sana/x"; do
  set -- $row; capped "$1" "${2/\#/ }"
  carry "$1" "plugins/$1/x.py" "$3" CARRY="$4 false main"; T="$W/$1"
  git -C "$T" push -q origin HEAD:refs/pull/1/head; run "$1" "$GREEN" CARRY="$4 false main"
  [ "$(cat "$T/rc")" = 14 ] && ! light_status "$T" >/dev/null && [ ! -f "$T/model-ran" ] && grep -q 'review cap reached (3)' "$T/run.out" \
    && ok "at the cap, $1 is refused as before" || bad "the cap let $1 through: $(tail -3 "$T/run.out")"
done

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
# A project whose only workflow is the road judge: its own jobs are no tests (PR 1968, round 4).
mkdir -p "$W/sroad/.github/workflows"; echo "name: road" > "$W/sroad/.github/workflows/road.yml"
mk_target sroad app/small.py 3 >/dev/null
run sroad '[{"name":"button","bucket":"skipping","workflow":"road"},{"name":"road ab12","bucket":"pass","workflow":"road"}]'
T="$W/sroad"
if ! light_status "$T" >/dev/null && grep -q 'full review: not light (this repo has no checks' "$T/run.out"; then
  ok "a small change where road.yml is the only workflow: a model reads it"
else
  bad "the road judge's own jobs passed for tests: $(grep -E 'light|full review' "$T/run.out" | head -3)"
fi
carry cdown plugins/f/x.py same CARRY="kipi-sync/main false main" CI=DOWN
T="$W/cdown"
if ! light_status "$T" >/dev/null && [ "$(cat "$T/rc")" = 9 ]; then
  ok "GitHub did not answer: no approval, exit 9"
else
  bad "a gh error was read as a repo with no checks: rc $(cat "$T/rc")"
fi
# The sync that brings road.yml to a project with no tests: no check will ever come, so waiting for one is exit 9 every day.
SK=q-system/.q-system/project-road.yml carry croad .github/workflows/road.yml same CARRY="kipi-sync/main false main" CI=NONE
T="$W/croad"
light_status "$T" >/dev/null && [ "$(cat "$T/rc")" = 0 ] && ok "the sync that brings road.yml to a project with no tests: approved" \
  || bad "the sync that brings road.yml waits for tests that do not exist: rc $(cat "$T/rc")"
carry cwf .github/workflows/x.yml same CARRY="kipi-sync/main false main" CI=NONE
T="$W/cwf"
if ! light_status "$T" >/dev/null && [ "$(cat "$T/rc")" = 9 ]; then
  ok "no check yet in a repo that has a workflow: still waits, exit 9"
else
  bad "a repo with a workflow was read as having no checks: rc $(cat "$T/rc")"
fi

# A SYNC PR PASSES THE SIZE DOOR ON PROOF, NOT ON ITS NAME: then no model reads it.
LINES_N=400 carry bigsame plugins/h/x.py same CARRY="kipi-sync/main false main"; T="$W/bigsame"
light_status "$T" >/dev/null && [ ! -f "$T/model-ran" ] && ok "a big exact carry: approved without a model" || bad "a big exact carry: $(tail -3 "$T/run.out")"
LINES_N=400 carry bigown plugins/i/x.py none CARRY="kipi-sync/main false main"; T="$W/bigown"
[ "$(cat "$T/rc")" = 14 ] && [ ! -f "$T/model-ran" ] && ok "a big carry with bytes of its own is not read" || bad "a big carry with its own bytes got through: $(tail -3 "$T/run.out")"

# The fixture's head never moves, so the fixed three-second settle wait is dead time.
printf '%s\n' '#!/usr/bin/env bash' '[ "${1:-}" = 3 ] || exec /bin/sleep "$@"' > "$STUB/sleep"; chmod +x "$STUB/sleep"
export KIPI_FLEET_API_KEYS=0  # the stubbed claude, not the API door this fixture lacks (rc 127 in CI)
refused() { [ "$(cat "$1/rc")" = 14 ] && [ ! -f "$1/model-ran" ] && grep -q 'REFUSING: PR #1 is too big' "$1/run.out"; }
# ONE PR WITH THE OLD EXCUSES (founder 2026-12-26: "We cannot have giant reviews anymore,
# anywhere"): the worker's branch, read once before. It meets the door on every road to a read.
mk_target sized app/tool.py 400 >/dev/null; T="$W/sized"; RV="$W/home-sized/.config/kipi/pr-reviews"
mkdir -p "$RV/codex"
for d in "$RV" "$RV/codex"; do printf 'FINDINGS:\nmajor|x|a:1\nEND FINDINGS\n' > "$d/assafkip_sized__pr-1-20260101-000000.md"; done
road() {  # road <label> <arguments> [env...]
  local label="$1"; ARGS="$2"; shift 2
  run sized "$GREEN" "$@"
  refused "$T" && ok "too big: $label" || bad "too big: $label got through (rc=$(cat "$T/rc")): $(tail -3 "$T/run.out")"
}
road "linear-worker.sh" "--issue ASK-1 --post --engine claude" KIPI_REVIEW_INVOKER=worker
[ "$(grep -c 'pr comment' "$T/gh.log")" = 1 ] && grep -q '"next_actor": "linear-worker.sh"' "$RV/assafkip_sized__pr-1.refused.json" \
  && ok "it says so on the PR once, and its record names the script that cuts it" || bad "no comment, or no next actor"
road "review-redrive.py through kipi-dispatch.sh" "--issue ASK-1 --post" KIPI_REVIEW_INVOKER=dispatcher
grep -q 'pr comment' "$T/gh.log" && bad "a second comment at the same head" || ok "the same head gets no second comment"
road "cap-ladder.py, delta and successor" "--issue ASK-1 --post" KIPI_ROUTE_SEAT=claude
road "cap-ladder.py, unread head" "--issue ASK-1 --post --full" KIPI_ROUTE_SEAT=claude
road "the second seat" "--engine codex --post --issue ASK-1" KIPI_ROUTE_SEAT=route KIPI_REVIEW_SEAT=route
road "pr-owner.py, lessons-daily.sh, kipi review" "--post"
road "hosted-review-gate.sh" "--post" "KIPI_REVIEW_EXPECT_HEAD=$(git -C "$T" rev-parse HEAD)"
[ "$(ls "$RV"/*.md | wc -l)" -eq 1 ] && ok "no refusal spent a round" || bad "a refusal wrote a review"
# A new road that starts a reader by itself, and not through pr-review-agent.sh, turns this red.
roads="$(cd "$SRC" && grep -lE "(fleet-run\.sh|bedrock_review\.py)['\"]* review " ./*.sh ./*.py "$ROOT/kipi" "$ROOT"/*.sh | sort | tr '\n' ' ')"
[ "$roads" = "./bedrock_review.py ./fleet-run.sh ./pr-review-agent.sh " ] && ok "only pr-review-agent.sh starts a reader" || bad "a reader is started by: $roads"
unset ARGS
mk_target silent app/tool.py 400 >/dev/null; run silent "$GREEN" BASE=THIRD KIPI_REVIEW_LIGHT=0; T="$W/silent"
refused "$T" && ok "GitHub silent twice: asked again, and measured" || bad "a silent answer opened the door: $(tail -3 "$T/run.out")"

# --- 9. the size door reads the carry fact on every seat (ASK-4617) --------
# The block is the real script text, not a copy: the light lane decides first,
# then the size door, on the same facts in every seat.
mk_target tbl-normal app/tool.py 100 >/dev/null
mk_target tbl-small app/tool.py 3 >/dev/null
mk_target tbl-big app/tool.py 400 >/dev/null
mk_target tbl-records .prd-os/reviews/x.md 400 >/dev/null
mk_target tbl-order .prd-os/reviews/x.md 400 >/dev/null
printf 'Y1 = 1\nY2 = 2\nY3 = 3\n' >> "$W/tbl-order/app/tool.py"
G -C "$W/tbl-order" commit -q -am "order close: 3 app lines"
SIZE_TABLE="$W/size-table"; mkdir -p "$SIZE_TABLE"
size_table_cell() {  # <seat-key> <seat label> <engine> <light> <target> <carry> <body> <kind>
  local sk="$1" label="$2" engine="$3" light="$4" target="$5" carry="$6" body="$7" kind="$8"
  local cell="$SIZE_TABLE/$kind-$sk"
  mkdir -p "$cell/records/codex" "$cell/ctx"
  python3 -c 'import json,sys; json.dump({"createdAt":"2099-01-01T00:00:00Z","body":sys.argv[2],"headRefName":"sana/ask-1-x"}, open(sys.argv[1], "w"))' \
    "$W/$target/pr.json" "$body"
  local out rc
  out="$(
    cd "$W/$target" || exit 99
    FX="$W/$target"; CARRY="$carry"; export FX CARRY
    PR=1; POST=1; REPLAY=0; ENGINE="$engine"; KIPI_REVIEW_LIGHT="$light"
    OUT_DIR="$cell/records"
    if [ "$engine" = codex ]; then
      ENGINE_DIR="$OUT_DIR/codex"; VERDICT_DIR="$OUT_DIR/codex"
    else
      ENGINE_DIR="$OUT_DIR"; VERDICT_DIR="$OUT_DIR"
    fi
    REVIEW_SLUG="assafkip/$target"; REVIEW_ROOT="$W/$target"; REVIEW_REPO="$W/$target"
    HEAD_SHA="$(git -C "$W/$target" rev-parse HEAD)"; PRIOR_ROUNDS=0
    SCRIPT_DIR="$W/skel/q-system/.q-system/scripts"; PR_CONTEXT_DIR="$cell/ctx"
    KIPI_GH_REPO_ARGS=""; REVIEW_REFUSED=14
    export PR POST REPLAY ENGINE KIPI_REVIEW_LIGHT ENGINE_DIR OUT_DIR VERDICT_DIR \
      REVIEW_SLUG REVIEW_ROOT REVIEW_REPO HEAD_SHA PRIOR_ROUNDS SCRIPT_DIR \
      PR_CONTEXT_DIR KIPI_GH_REPO_ARGS REVIEW_REFUSED
    . "$SCRIPT_DIR/repo-slug-lib.sh"
    . "$SCRIPT_DIR/pr-verdict-lib.sh"
    . "$SCRIPT_DIR/review-risk-lib.sh"
    eval "$(sed -n '/^light_lane_why() {/,/^size_door$/p' "$AGENT")"
  2>&1)"
  rc=$?
  case "$kind" in
    fork|carry|big|exception|short) [ "$rc" = 14 ] && grep -q 'REFUSING:' <<<"$out" ;;
    # A warning or a missing function also lets a PR through, and would prove nothing here.
    *) [ "$rc" = 0 ] && ! grep -qE 'REFUSING:|WARN|not found|rror:' <<<"$out" ;;
  esac
}
for kind in normal small carry fork records order big exception short; do
  case "$kind" in
    normal) target=tbl-normal; carry=""; body="" ;;
    small) target=tbl-small; carry=""; body="" ;;
    carry) target=tbl-big; carry="kipi-sync/main false main"; body="" ;;
    fork) target=tbl-big; carry="kipi-sync/main true main"; body="" ;;
    records) target=tbl-records; carry=""; body="" ;;
    order) target=tbl-order; carry=""; body="" ;;
    big) target=tbl-big; carry=""; body="" ;;
    exception) target=tbl-big; carry=""; body="Size-exception: this generated migration cannot be split safely" ;;
    short) target=tbl-big; carry=""; body="Size-exception: too short" ;;
  esac
  wrong=""
  for seat in first second light; do
    case "$seat" in
      first) label="first reader"; engine=claude; light=0 ;;
      second) label="second reader"; engine=codex; light=1 ;;
      light) label="light lane"; engine=claude; light=1 ;;
    esac
    size_table_cell "$seat" "$label" "$engine" "$light" "$target" "$carry" "$body" "$kind" \
      || wrong="$wrong $label,"
  done
  if [ -z "$wrong" ]; then
    ok "$kind: all three seats"
  else
    bad "$kind: wrong seat:$wrong"
  fi
done

echo "PASS: $PASS  FAIL: $FAILS"
[ "$FAILS" -eq 0 ]
