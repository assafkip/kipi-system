#!/usr/bin/env bash
# fleet-run.sh -- the one door for every NON-Claude model a fleet build or review
# launches (RULE-2026-12-19-ROUTE, ASK-7393). fleet-claude.sh stays the door for
# Claude; this is its sibling for Bedrock (Ergo, Kimi) and the two Codex logins.
#
#   fleet-run.sh build  --model bedrock:<id> --dir <tree> -- <prompt>
#   fleet-run.sh review --model bedrock:<id> --prompt-file <f> [--context-dir <d>] [--files-from <f>] [--root <tree>]
#   fleet-run.sh review --model codex:<primary|secondary> --root <dir> --codex-model <m> -- <prompt>
#   fleet-run.sh ask    --model bedrock:<id> --prompt-file <f>   (one question: no tree, no tools, never a review)
#   fleet-run.sh codex-exec [--model codex:<primary|secondary>] -- <codex exec args...>   (the worker's Codex runner)
#
# WHY ONE DOOR: the coverage test (tests/test_ticket_route.py) refuses a build or
# review site that launches opencode, codex exec or Bedrock itself. Profile, region
# and login dirs then live in model-routing.json and nowhere else.
#
# A BUILD ONLY EDITS. Every `opencode run` here loads the claude-safety-bridge
# OpenCode plugin (ASK-7392), which refuses destructive git, `gh pr merge`,
# credential paths and writes under .claude/. So commit, push and PR are the
# worker's, after this returns (commit_runner_edits, then its push/PR block).
#
# EXIT CONTRACT, read by the callers:
#   0   the model ran (its own text on stdout; the caller judges it)
#   75  Bedrock unreachable: for a build, every bedrock: link of the chain refused
#       (ASK-7844). stdout is EXACTLY the line `bedrock is unreachable`,
#       which env-failure-lib.sh's ENV_MARKERS reads as the machine refusing, so
#       the worker HOLDS the ticket instead of charging it an attempt. Never a
#       silent fall back to Opus: the founder's goal is fewer Claude tokens, and a
#       loud hold is visible where a quiet Opus build is not (plan, Patterns).
#   76  the Codex login is not provisioned on this machine (no auth.json in its
#       home). The review chain skips to the next link; it is not an outage.
#   77  seat memory skipped a recently dead seat, with its reason on stderr (ASK-3829).
#   other  the model's own failure, passed through.
#
# Test seams: KIPI_OPENCODE_BIN, KIPI_CODEX_BIN, KIPI_BEDROCK_PROBE (a command that
# exits 0 for reachable). The probe costs one tiny Converse call (about 1 s).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# git grep without gigabytes of memory (ASK-7562). A missing wrapper leaves the plain git.
[ ! -x "${HOME:-}/.local/state/kipi/shims/git" ] || export PATH="$HOME/.local/state/kipi/shims:$PATH"
OPENCODE="${KIPI_OPENCODE_BIN:-opencode}"
CODEX="${KIPI_CODEX_BIN:-codex}"

die() { echo "fleet-run: $*" >&2; exit 2; }
# The reason for an exit 75 goes HERE, never to stderr. Callers capture 2>&1, and
# is_environmental needs the marker to be the WHOLE output: a second explaining
# line made the worker charge a Bedrock outage to the ticket (test-worker-build-route.sh
# U2, red on the first draft of this door).
unreachable() {  # unreachable <reason>
  local log="${KIPI_STATE_DIR:-$HOME/.config/kipi}/fleet-run.log"
  mkdir -p "$(dirname "$log")" 2>/dev/null && printf '%s %s\n' "$(date -u +%FT%TZ)" "$1" >> "$log" 2>/dev/null
  echo "bedrock is unreachable"
  exit 75
}

seat_down() {  # seat_down <ask|look> <link> [codex-model] -> 0 and its skip reason (ASK-3829)
  local why rc
  why="$(python3 "$HERE/model_route.py" seat "$1" --link "$2" ${3:+--model "$3"})"; rc=$?
  [ "$rc" = 77 ] || return 1
  printf '%s\n' "$why"
}

seat_says() {  # seat_says <link> <rc> [reason]: how the call ended. A seat that was asked is always reported (PR 1819)
  python3 "$HERE/model_route.py" seat result --link "$1" --rc "$2" --why "${3:-}" >/dev/null 2>&1
}

fall_log() {  # fall_log <line>: one line per fall down the build chain (ASK-7844)
  local log="${KIPI_STATE_DIR:-$HOME/.config/kipi}/fleet-run.log"
  mkdir -p "$(dirname "$log")" 2>/dev/null && printf '%s build fall: %s\n' "$(date -u +%FT%TZ)" "$1" >> "$log" 2>/dev/null
  return 0
}

build_log() {  # build_log <link> <seconds> <rc> <edited>: the one build whose output returns
  local log="${KIPI_STATE_DIR:-$HOME/.config/kipi}/fleet-run.log" repo
  repo="$(git -C "$DIR" remote get-url origin 2>/dev/null || true)"; repo="${repo##*/}"; repo="${repo%.git}"
  mkdir -p "$(dirname "$log")" 2>/dev/null && printf '%s build model=%s seconds=%s rc=%s edited=%s ticket=%s repo=%s branch=%s\n' \
    "$(date -u +%FT%TZ)" "$1" "$2" "$3" "$4" "${KIPI_DISPATCHED_ISSUE:-none}" "${repo:-none}" "${build_branch:-none}" >> "$log" 2>/dev/null
  return 0
}

# BEDROCK REFUSED THE REQUEST, NOT THE AGENT FAILING (ASK-7844). Measured 2026-12-21:
# opencode exits 1 and prints one `Error:` line ("The provided request is not valid",
# "invalid_prompt", "is not available for this account"), within seconds and with no
# edit. Only an `Error:` line counts, so an agent that quotes these words does not.
BUILD_REFUSAL_RE='^Error: .*(provided request is not valid|invalid_prompt|model rejected this prompt|not available for this account|ThrottlingException|Too many requests|ServiceUnavailable|ModelNotReady|security token included in the request is expired)'
refusal_line() {  # refusal_line <out-file> -> the refusal line, ANSI stripped, <=160 chars
  local esc; esc="$(printf '\033')"  # BSD sed has no \x1b
  sed "s/${esc}\[[0-9;]*m//g" "$1" 2>/dev/null | grep -iE "$BUILD_REFUSAL_RE" | head -1 | cut -c1-160
}

tree_print() {  # tree_print <dir> -> HEAD plus the CONTENT of every change, or "" when not a git tree
  # Content, not paths (PR #1457 round 1, major): a file already dirty before the
  # link ran keeps the same porcelain line when the link edits it again, so a path
  # list read a real edit as "no edit" and the next link built on it.
  local head
  head="$(git -C "$1" rev-parse HEAD 2>/dev/null)" || return 0
  printf '%s\n%s\n%s' "$head" \
    "$(git -C "$1" diff HEAD --binary 2>/dev/null | shasum | cut -c1-40)" \
    "$(cd "$1" && git ls-files -o --exclude-standard -z 2>/dev/null | LC_ALL=C sort -z | xargs -0 shasum 2>/dev/null | shasum | cut -c1-40)"
}

# A SEAT WITHOUT TOOLS NEVER GETS A CODE CHANGE (ASK-7844). Checked here because every
# caller comes through here, a hand-run /issue-review included. The changed files come from
# --files-from, the prompt's own diff and pr.diff in the context dir, joined; with none of
# them there is nothing to judge, so it refuses. Before any call, exit 2.
review_door() {
  local why
  why="$(python3 "$HERE/model_route.py" review-door --model "$MODEL" ${FILES_FROM:+--files-from "$FILES_FROM"} \
           --diff-from "$PROMPT_FILE" ${CONTEXT_DIR:+--diff-from "$CONTEXT_DIR/pr.diff"} ${ROOT:+--root "$ROOT"} \
           ${BRANCH:+--branch "$BRANCH"} 2>/dev/null)" \
    || die "${why:-model_route.py review-door gave no answer}"
  TREE=""; [ "$why" = shell ] && TREE="$ROOT"   # a shell for a change with code, never for text
}

bedrock_env() {  # sets AWS_PROFILE and AWS_REGION from the table, or exits 75
  local pr
  pr="$(python3 "$HERE/model_route.py" bedrock 2>/dev/null)" || unreachable "no routes.bedrock row in model-routing.json"
  export AWS_PROFILE="${pr% *}" AWS_REGION="${pr#* }"
}

probe() {  # probe <bedrock-model-id>
  if [ -n "${KIPI_BEDROCK_PROBE:-}" ]; then
    bash -c "$KIPI_BEDROCK_PROBE" _ "$1" >/dev/null 2>&1
  else
    python3 "$HERE/bedrock_review.py" probe --model "$1" >/dev/null
  fi
}

# THE FIXED TEST BUDGET (ASK-7422). The founder's ruling is per-issue, not a
# broad regression sweep. Prepended here, at the door, so EVERY build:bedrock
# caller gets it; nothing downstream has to remember to add it.
ergo_build_prompt() {  # ergo_build_prompt <ticket-prompt>
  cat <<'EOF'
TEST BUDGET (fixed per issue; this overrides any broader test habit):
- Run the required check from this ticket plus one mutant per new decision point, each against the one test file that should kill it.
- Run only the test file(s) named in this ticket and the one test file you add. Use at most one neighbouring test file, named by path, and only when it calls the changed function by name and the change alters that function's contract.
- No main suite, no sweeps, no bare pytest over a directory. CI runs the full suite once per PR.
- To run a test against main: when `git diff --quiet origin/main` passes, your own tree is main, so run it there. Otherwise unpack only the folders that test needs (`git archive origin/main <folder>`), never the whole repo.

EOF
  printf '%s' "$1"
}

# EVERY SHELL COMMAND GETS A HARD 120s TIMEOUT (ASK-7422). OpenCode's own
# foreground timer MOVES a command to the background at 120s; it does not stop
# it, which is how 11 commands survived for hours. Its config has no hard bash
# timeout either. The wrapper below is injected as this build's shell, so every
# shell call, including a subagent's, runs under the same cap. The worker's
# 1800s wall clock stays separate: this bounds one command, not the whole build.
# KIPI_FLEET_SHELL_TIMEOUT is a test seam; the worker never sets it.
SHELL_TIMEOUT_SECONDS=120
case "${KIPI_FLEET_SHELL_TIMEOUT:-}" in
  "") ;;
  *[!0-9]*|0) echo "fleet-run: KIPI_FLEET_SHELL_TIMEOUT='${KIPI_FLEET_SHELL_TIMEOUT}' is not a positive whole number; using 120" >&2 ;;
  *) SHELL_TIMEOUT_SECONDS="$KIPI_FLEET_SHELL_TIMEOUT" ;;
esac
export KIPI_FLEET_SHELL_TIMEOUT="$SHELL_TIMEOUT_SECONDS"

# prepare_timeout_shell: write the shell wrapper and print its path. Kept in
# KIPI_STATE_DIR rather than a shared /tmp path so another user cannot replace
# a command runner between builds. The child deliberately stays in OpenCode's
# process group: the worker's 1800s kill must still reach it.
prepare_timeout_shell() {
  local dir="${KIPI_STATE_DIR:-$HOME/.config/kipi}/fleet-shell"
  local wrapper="$dir/opencode-shell-timeout" tmp="$dir/.opencode-shell-timeout.$$"
  mkdir -p "$dir" 2>/dev/null || return 1
  cat > "$tmp" <<'PY'
#!/usr/bin/env python3
import os
import shlex
import signal
import subprocess
import sys
import time

limit = int(os.environ.get("KIPI_FLEET_SHELL_TIMEOUT", "120"))
shell = os.environ.get("KIPI_FLEET_REAL_SHELL") or os.environ.get("SHELL") or "/bin/zsh"
if not os.path.isfile(shell) or not os.access(shell, os.X_OK):
    shell = "/bin/zsh"
# Keep the flags OpenCode passed before -c (it runs zsh as `-l -c`), and make the
# shell a login shell either way: a non-login zsh never reads the profile, so
# /opt/homebrew/bin (codex, kipi) is missing from PATH (PR #1286 review, major).
argv = sys.argv[1:]
if "-c" in argv:
    flags, command = argv[:argv.index("-c")], " ".join(argv[argv.index("-c") + 1:argv.index("-c") + 2])
else:
    flags, command = [], " ".join(argv)
# A login shell rebuilds PATH and can put /usr/bin before the build guard. Run the
# command with the guard first, so every plain `git` the builder runs is checked.
guard = os.environ.get("KIPI_FLEET_GIT_GUARD_DIR", "")
if guard:
    command = "export PATH=%s:\"$PATH\"; %s" % (shlex.quote(guard), command)
if os.path.basename(shell) in ("zsh", "bash") and "-l" not in flags and "--login" not in flags:
    flags = ["-l"] + flags


def descendants(root):
    try:
        rows = subprocess.check_output(["ps", "-eo", "pid=,ppid="], text=True).splitlines()
    except Exception:
        return []
    kids = {}
    for row in rows:
        parts = row.split()
        if len(parts) != 2:
            continue
        try:
            pid, ppid = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        kids.setdefault(ppid, []).append(pid)
    found, stack = [], list(kids.get(root, ()))
    while stack:
        pid = stack.pop()
        found.append(pid)
        stack.extend(kids.get(pid, ()))
    return found


def alive(pid):
    try:
        stat = subprocess.check_output(["ps", "-o", "stat=", "-p", str(pid)],
                                       text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return False
    return bool(stat) and not stat.startswith("Z")


child = subprocess.Popen([shell, *flags, "-c", command])
try:
    rc = child.wait(timeout=limit)
except subprocess.TimeoutExpired:
    victims = descendants(child.pid) + [child.pid]
    for pid in victims:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + 1
    while time.monotonic() < deadline and any(alive(pid) for pid in victims):
        time.sleep(0.05)
    for pid in victims:
        if alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    try:
        child.wait(timeout=1)
    except Exception:
        pass
    shown = " ".join(command.split())
    if len(shown) > 200:
        shown = shown[:197] + "..."
    print("fleet-run: HANG KILLED after %ss: %s" % (limit, shown), file=sys.stderr, flush=True)
    sys.exit(124)
sys.exit(128 + -rc if rc < 0 else rc)
PY
  chmod +x "$tmp" 2>/dev/null && mv -f "$tmp" "$wrapper" 2>/dev/null || {
    rm -f "$tmp" 2>/dev/null
    return 1
  }
  printf '%s\n' "$wrapper"
}

# OPENCODE_CONFIG_CONTENT sits above project config, so the build cannot be
# talked out of its shell cap by a target repo's opencode.json. Existing content
# is preserved; only `shell` is replaced.
timeout_config() {  # timeout_config <wrapper> <model-id>
  python3 - "$1" "$2" <<'PY'
import json, os, sys
raw = os.environ.get("OPENCODE_CONFIG_CONTENT", "").strip()
try:
    cfg = json.loads(raw) if raw else {}
except Exception:
    cfg = {}
if not isinstance(cfg, dict):
    cfg = {}
cfg["shell"] = sys.argv[1]
model = sys.argv[2]
# ASK-7844: Linear's MCP added CreateFile on 2026-12-21 with content maxLength
# 69905068. Bedrock Ergo rejects that tool schema ("The provided request is not
# valid"). The DoR fixed the candidate order: dropping the reasoning/thinking
# config and capping max output tokens both still failed; stripping tool schemas
# passed. Keep that one override on Ergo alone.
tools = cfg.get("tools") if isinstance(cfg.get("tools"), dict) else {}
if model == "bedrock:us.amazon.ergo-1.0":
    tools["linear_*"] = False
    # A build never reads the founder's notes. Kimi needs no line: it does not come here (ASK-7844).
    tools["miyo_*"] = False
if tools:
    cfg["tools"] = tools
print(json.dumps(cfg, separators=(",", ":")))
PY
}

codex_login_home() {  # <primary|secondary> -> its CODEX_HOME; exit 76 when not logged in here
  local home
  home="$(python3 "$HERE/model_route.py" codex-home "$1")" || die "no routes.codex_homes.$1 row"
  # A presence test, never a read: the login file is a credential.
  if [ ! -f "$home/auth.json" ]; then
    echo "fleet-run: codex $1 login not provisioned here ($home has no auth.json); skipping this link" >&2
    exit 76
  fi
  printf '%s' "$home"
}

# A BUILD'S TEMP FOLDER ENDS WITH THE BUILD (ASK-7444). OpenCode's scratch is
# $TMPDIR/opencode, one folder for all builds, and nothing emptied it for a day. On
# 2026-12-23 one ticket's builds unpacked main there twice to run one test, 0.5 GB each,
# and the disk went under its 5 GB floor. The worker's timeout sends TERM and then KILL,
# and no trap outlives KILL, so each build also removes the folders whose build (the pid in
# the name) is gone. They sit inside $TMPDIR/opencode, where disk_janitor.py's opencode-tmp
# rule is the last net.
# drop_build_tmp opens the folders first: rm cannot empty a write-protected one, and the first
# live build kept 48 KB because a test it ran had made some. Folders only: a file in here can
# be a hard link into a real repo, and its mode would change there too.
drop_build_tmp() {
  find "$1" -type d ! -perm -u+rwx -exec chmod u+rwx {} \; 2>/dev/null
  rm -rf -- "$1"
}
own_build_tmp() {
  local base="${TMPDIR:-/tmp}/opencode" d pid
  mkdir -p "$base" || return 1
  for d in "$base"/build-*.*; do
    [ -d "$d" ] || continue
    pid="${d##*/build-}"; pid="${pid%%.*}"
    case "$pid" in ''|*[!0-9]*) continue ;; esac
    kill -0 "$pid" 2>/dev/null || drop_build_tmp "$d"
  done
  build_tmp="$(mktemp -d "$base/build-$$.XXXXXX")" || return 1
  trap 'drop_build_tmp "$build_tmp"' EXIT  # bash runs it on TERM too
  export TMPDIR="$build_tmp"
}

# A BUILD ONLY EDITS; IT DOES NOT MOVE THE BRANCH IT BUILDS ON (ASK-3817). A git
# wrapper first on the builder's PATH refuses branch-moving commands before git
# runs, and a reference-transaction hook is the backstop for an absolute git path.
# Both are scoped to KIPI_BUILD_TREE, so tests the builder runs in their own temp
# repos keep working. The worker commits after this returns.
BUILD_GIT_ENV=()
build_git_guard_start() {  # build_git_guard_start <tmp> <tree>
  local tmp="$1" tree="$2" bindir="$1/git-guard-bin" hooks="$1/git-hooks" n guards parent gitdir include target_conf
  mkdir -p "$bindir" "$hooks" 2>/dev/null || return 1
  cat > "$bindir/git" <<'SH'
#!/usr/bin/env bash
# git for a fleet build: branch-moving commands are refused in the build tree
# only. Everything else, and every command in another repo, reaches the real git.
set -f
self="$0"
target="${KIPI_BUILD_TREE:-}"
[ -z "$target" ] || target="$(cd "$target" 2>/dev/null && pwd -P)" || target=""
work="$PWD"
args=("$@")
i=0
while [ "$i" -lt "${#args[@]}" ]; do
  a="${args[$i]}"
  case "$a" in
    -C)
      p="${args[$((i+1))]:-}"
      case "$p" in /*) work="$p" ;; *) work="$work/$p" ;; esac
      i=$((i+2)) ;;
    -c|--git-dir|--work-tree|--namespace|--exec-path) i=$((i+2)) ;;
    --git-dir=*|--work-tree=*|--namespace=*|--exec-path=*|-*) i=$((i+1)) ;;
    *) break ;;
  esac
done
if [ -n "$target" ]; then
  work="$(cd "$work" 2>/dev/null && pwd -P)" || work=""
  case "$work/" in
    "$target"/*)
      cmd="${args[$i]:-}"
      case "$cmd" in
        reset|rebase|merge|pull|switch|checkout|read-tree|restore|stash|am|cherry-pick|revert|commit|clean)
          printf 'fleet-run: BUILD DOOR: git %s may not move the branch of a build (ASK-3817)\n' "$cmd" >&2
          exit 1 ;;
        branch)
          case " $* " in
            *" -f "*|*" --force "*|*" -d "*|*" -D "*|*" --delete "*|*" -m "*|*" -M "*|*" --move "*|*" -c "*|*" -C "*|*" --copy "*)
              echo "fleet-run: BUILD DOOR: git branch may not move the branch of a build (ASK-3817)" >&2
              exit 1 ;;
          esac ;;
        update-ref|symbolic-ref)
          printf 'fleet-run: BUILD DOOR: git %s may not move the branch of a build (ASK-3817)\n' "$cmd" >&2
          exit 1 ;;
      esac
      ;;
  esac
fi
old=${IFS-}; IFS=:
guards="${KIPI_FLEET_GIT_GUARD_DIRS:-}"
for d in $PATH; do
  [ -n "$d" ] && [ -f "$d/git" ] && [ -x "$d/git" ] || continue
  if [ -n "$guards" ]; then
    case ":$guards:" in *":$d:"*) continue ;; esac
  fi
  [ "$d/git" -ef "$self" ] && continue
  IFS=$old
  exec "$d/git" "$@"
done
IFS=$old
exec /usr/bin/git "$@"
SH
  chmod +x "$bindir/git" 2>/dev/null || return 1
  cat > "$hooks/reference-transaction" <<'SH'
#!/bin/sh
[ "${1:-}" = prepared ] || exit 0
target="${KIPI_BUILD_TREE:-}"
[ -n "$target" ] || exit 0
top="$(git rev-parse --show-toplevel 2>/dev/null)" || exit 0
top="$(cd "$top" 2>/dev/null && pwd -P)" || exit 0
target="$(cd "$target" 2>/dev/null && pwd -P)" || exit 0
[ "$top" = "$target" ] || exit 0
while read -r old new ref; do
  case "$ref" in
    refs/heads/*|HEAD)
      printf 'fleet-run: BUILD DOOR: a build may not move %s (ASK-3817)\n' "$ref" >&2
      exit 1
      ;;
  esac
done
exit 0
SH
  chmod +x "$hooks/reference-transaction" 2>/dev/null || return 1
  n="${GIT_CONFIG_COUNT:-0}"; case "$n" in ''|*[!0-9]*) n=0 ;; esac
  # A nested build has both guards on PATH. Carry every guard directory down so
  # the inner and outer wrappers skip each other instead of execing back and forth.
  guards="${KIPI_FLEET_GIT_GUARD_DIRS:-}"
  parent="${KIPI_FLEET_GIT_GUARD_DIR:-}"
  if [ -n "$parent" ]; then
    case ":$guards:" in *":$parent:"*) ;; *) guards="${guards:+$guards:}$parent" ;; esac
  fi
  case ":$guards:" in *":$bindir:"*) ;; *) guards="${guards:+$guards:}$bindir" ;; esac
  # Scope the guard's hooks to THIS repo, not every repo the builder touches.
  # A plain core.hooksPath here replaced the hooks of every temp/fixture repo a
  # build tests. The conditional include is loaded by every child git, but it
  # names only the build tree's git dir, so an absolute git still meets the
  # reference-transaction backstop there while other repos keep their hooks.
  BUILD_GIT_ENV=(env "PATH=$bindir:$PATH" "KIPI_BUILD_TREE=$tree" "KIPI_FLEET_GIT_GUARD_DIR=$bindir"
    "KIPI_FLEET_GIT_GUARD_DIRS=$guards")
  gitdir="$(git -C "$tree" rev-parse --absolute-git-dir 2>/dev/null || true)"
  if [ -n "$gitdir" ]; then
    include="$tmp/git-guard-include.conf"
    target_conf="$tmp/git-guard-target.conf"
    git config -f "$target_conf" core.hooksPath "$hooks" 2>/dev/null || return 1
    git config -f "$include" "includeIf.gitdir:$gitdir.path" "$target_conf" 2>/dev/null || return 1
    BUILD_GIT_ENV+=("GIT_CONFIG_COUNT=$((n+1))" "GIT_CONFIG_KEY_$n=include.path" "GIT_CONFIG_VALUE_$n=$include")
  fi
}

# If a build moved its branch anyway (a git the wrapper and hook could not see),
# put the branch back on its start commit and keep the builder's commits on a ref.
build_branch_restore() {  # <dir> <branch> <start-head> <out-file>
  local dir="$1" branch="$2" head="$3" out="$4" now_branch now_head ref
  [ -n "$head" ] || return 0
  now_head="$(git -C "$dir" rev-parse -q --verify HEAD 2>/dev/null || true)"
  now_branch="$(git -C "$dir" symbolic-ref --short -q HEAD 2>/dev/null || true)"
  [ "$now_head" = "$head" ] && [ "$now_branch" = "$branch" ] && return 0
  if [ -n "$now_head" ] && [ "$now_branch" = "$branch" ] \
     && git -C "$dir" merge-base --is-ancestor "$head" "$now_head" 2>/dev/null; then
    return 0
  fi
  ref="refs/kipi/build-moved/${KIPI_DISPATCHED_ISSUE:-build}/$(date -u +%Y%m%dT%H%M%SZ)"
  [ -z "$now_head" ] || git -C "$dir" update-ref "$ref" "$now_head" 2>/dev/null || true
  if [ -n "$branch" ]; then
    git -C "$dir" checkout -B "$branch" "$head" >>"$out" 2>&1 \
      || git -C "$dir" checkout -f -B "$branch" "$head" >>"$out" 2>&1
  else
    git -C "$dir" checkout -f "$head" >>"$out" 2>&1
  fi
  printf 'fleet-run: BUILD DOOR: the builder moved %s; restored to %s, its commits kept at %s\n' \
    "${branch:-HEAD}" "$head" "$ref" >>"$out"
  fall_log "${KIPI_DISPATCHED_ISSUE:-no ticket} builder moved ${branch:-HEAD}; restored to $head, commits kept at $ref"
}

verb="${1:-}"; shift || true
MODEL=""; DIR=""; PROMPT_FILE=""; CONTEXT_DIR=""; ROOT=""; BRANCH=""; FILES_FROM=""; CODEX_MODEL=""; SANDBOX="-s read-only"
while [ $# -gt 0 ]; do
  case "$1" in
    --model) MODEL="${2:-}"; shift 2 ;;
    --dir) DIR="${2:-}"; shift 2 ;;
    --prompt-file) PROMPT_FILE="${2:-}"; shift 2 ;;
    --context-dir) CONTEXT_DIR="${2:-}"; shift 2 ;;
    --files-from) FILES_FROM="${2:-}"; shift 2 ;;
    --root) ROOT="${2:-}"; shift 2 ;;
    --branch) BRANCH="${2:-}"; shift 2 ;;
    --codex-model) CODEX_MODEL="${2:-}"; shift 2 ;;
    --sandbox) SANDBOX="${2:-}"; shift 2 ;;
    --) shift; break ;;
    *) die "unknown argument: $1" ;;
  esac
done

case "$verb:$MODEL" in
  build:bedrock:*)
    id="${MODEL#bedrock:}"
    [ -n "$DIR" ] && [ -d "$DIR" ] || die "build needs --dir <an existing tree>"
    [ $# -ge 1 ] || die "build needs a prompt after --"
    bedrock_env
    timeout_shell="$(prepare_timeout_shell)" || die "could not install the 120s shell timeout"
    [ -x "$timeout_shell" ] || die "shell timeout wrapper is not executable: $timeout_shell"
    export KIPI_FLEET_REAL_SHELL="${KIPI_FLEET_REAL_SHELL:-${SHELL:-/bin/zsh}}"
    base_config="${OPENCODE_CONFIG_CONTENT:-}"
    own_build_tmp || die "no temp folder for the build"
    build_git_guard_start "$build_tmp" "$DIR" || die "could not install the build branch guard"
    # A REFUSED BUILD MOVES DOWN THE CHAIN, NEVER CLOSED (founder 2026-12-21, ASK-7844):
    # --model first, then the row's first link (Kimi), then its fallback's bedrock: links (Ergo). On
    # 2026-12-21 one bad Linear tool schema made Bedrock refuse every Ergo build and
    # the fleet built nothing for hours. The claude:seat link is the worker's: this
    # is the non-Claude door. Every fall is one line in fleet-run.log with its reason.
    # Only when every link refused does the build exit 75, the worker's hold.
    links="$MODEL"
    for l in $(env -u KIPI_ROUTE_SEAT python3 "$HERE/model_route.py" pick --job worker 2>/dev/null) \
             $(python3 "$HERE/model_route.py" fallback --job worker 2>/dev/null); do
      case "$l" in
        bedrock:*)
          case " $links ${KIPI_LINKS_ASKED:-} " in
            *" $l "*) ;;
            *) links="$links $l" ;;
          esac ;;
      esac
    done
    why=""
    for link in $links; do
      link_started=$SECONDS
      lid="${link#bedrock:}"
      if down="$(seat_down ask "$link")"; then
        why="${why:+$why; }$lid skipped, $down"
        fall_log "$why; next link"
        continue
      fi
      if ! probe "$lid"; then
        seat_says "$link" 75 "$lid did not answer a probe on profile $AWS_PROFILE/$AWS_REGION"
        why="${why:+$why; }$lid did not answer a probe on profile $AWS_PROFILE/$AWS_REGION"
        fall_log "$why; next link"
        continue
      fi
      seat_says "$link" 0
      OPENCODE_CONFIG_CONTENT="$base_config"
      OPENCODE_CONFIG_CONTENT="$(timeout_config "$timeout_shell" "$link")" || die "could not configure the shell timeout"
      export OPENCODE_CONFIG_CONTENT
      before="$(tree_print "$DIR")"
      build_branch="$(git -C "$DIR" symbolic-ref --short -q HEAD 2>/dev/null || true)"
      build_head="$(git -C "$DIR" rev-parse -q --verify HEAD 2>/dev/null || true)"
      out="$(mktemp "${TMPDIR:-/tmp}/fleet-run-build.XXXXXX")" || die "no temp file for the build output"
      # --auto: headless, no permission prompts (proven 2026-12-19, opencode 1.19.5;
      # there is no --standalone flag). Plain text out, not --format json, so the
      # worker's log and its environmental classifier read the same bytes as before.
      # Kimi builds over Converse in the closed shell of bedrock_review.py (ASK-7844): through
      # opencode, Bedrock refused every Kimi request ("The provided request is not valid").
      case "$link" in
        bedrock:*kimi*)
          # The shell has no network, and the worker's prompt says to read the ticket in Linear.
          # So the ticket travels in the prompt, as it does for Codex; without it, no build.
          ticket=""
          if [ -n "${KIPI_DISPATCHED_ISSUE:-}" ]; then
            ticket="$(python3 "$HERE/linear-sync.py" comments "$KIPI_DISPATCHED_ISSUE" --with-description 2>/dev/null | head -c 16000)"
            if [ -z "$ticket" ]; then
              rm -f "$out"; why="${why:+$why; }$lid got no build: the text of $KIPI_DISPATCHED_ISSUE could not be read"
              fall_log "$why; next link"
              continue
            fi
          fi
          pfile="$(mktemp "${TMPDIR:-/tmp}/fleet-run-prompt.XXXXXX")" || die "no temp file for the build prompt"
          { ergo_build_prompt "$1"
            [ -z "$ticket" ] || printf '\n\n=== %s, read from Linear for you: do not call Linear, gh or kipi ===\n%s\n' "$KIPI_DISPATCHED_ISSUE" "$ticket"
          } > "$pfile"
          # The build ends 90 s before the worker's clock, which this script shares (SECONDS counts
          # from its start): Kimi's work goes into the tree at the end, and a TERM leaves no time for it.
          "${BUILD_GIT_ENV[@]}" python3 "$HERE/bedrock_review.py" build --model "$lid" --prompt-file "$pfile" --tree "$DIR" \
            --seconds $(( ${KIPI_BUILD_SECONDS:-1800} - SECONDS - 90 )) > "$out" 2>&1
          rc=$?; rm -f "$pfile"
          build_branch_restore "$DIR" "$build_branch" "$build_head" "$out"
          line="$(refusal_line "$out")"
          if [ "$rc" = 75 ]; then
            line="${line:-$(tail -1 "$out")}"
            # 75 is the hold: the worker commits nothing after it. Edits that are there are a failed build.
            [ "$(tree_print "$DIR")" = "$before" ] || rc=1
          fi ;;
        *)
          # </dev/null: opencode reads an open stdin to its end first, so a build started by hand
          # waited 14 minutes for 2 seconds of work (2026-12-24, ASK-7973).
          "${BUILD_GIT_ENV[@]}" "$OPENCODE" run -m "amazon-bedrock/$lid" --auto --dir "$DIR" "$(ergo_build_prompt "$1")" </dev/null > "$out" 2>&1
          rc=$?
          build_branch_restore "$DIR" "$build_branch" "$build_head" "$out"
          line="$(refusal_line "$out")" ;;
      esac
      # A REFUSAL IS A NO-EDIT REFUSAL (PR #1411 second seat, major). A link that
      # edited the tree and then failed did work: the next link would build on edits
      # nothing recorded and commit them under its own name. Its output and exit go
      # to the worker, which commits and judges them as before. A tree that cannot
      # be read (not git) never falls, for the same reason.
      if [ "$rc" != 0 ] && [ -n "$line" ] && [ -n "$before" ] && [ "$(tree_print "$DIR")" = "$before" ]; then
        rm -f "$out"
        seat_says "$link" "$rc" "$line"
        why="${why:+$why; }$lid refused the build (rc=$rc: $line)"
        fall_log "$why; next link"
        continue
      fi
      [ "$link" = "$MODEL" ] || echo "fleet-run: built on $link after: $why"
      edited=0
      [ "$(tree_print "$DIR")" = "$before" ] || edited=1
      build_log "$link" "$((SECONDS - link_started))" "$rc" "$edited"
      cat "$out"; rm -f "$out"
      exit "$rc"
    done
    unreachable "every bedrock link refused ($why); the worker holds the ticket"
    ;;
  ask:bedrock:*)
    # A question, not a review (ASK-3829): the model gets this text and nothing else, no tree and no
    # shell, and no reviewer reads the answer. So there is no change whose builder the door could ask for.
    id="${MODEL#bedrock:}"
    [ -n "$PROMPT_FILE" ] && [ -f "$PROMPT_FILE" ] || die "ask needs --prompt-file <file>"
    [ -z "$CONTEXT_DIR$FILES_FROM$ROOT" ] || die "ask takes a question only; a change goes through review"
    why="$(seat_down ask "$MODEL")" && { echo "fleet-run: $MODEL skipped, $why" >&2; exit 77; }
    bedrock_env
    python3 "$HERE/bedrock_review.py" ask --model "$id" --prompt-file "$PROMPT_FILE"; rc=$?
    seat_says "$MODEL" "$rc" "ask"
    [ "$rc" = 75 ] && unreachable "$id gave no answer (bedrock_review.py exit 75)"
    exit "$rc"
    ;;
  review:bedrock:*)
    id="${MODEL#bedrock:}"
    [ -n "$PROMPT_FILE" ] && [ -f "$PROMPT_FILE" ] || die "review needs --prompt-file <file>"
    review_door
    why="$(seat_down ask "$MODEL")" && { echo "fleet-run: $MODEL skipped, $why" >&2; exit 77; }
    bedrock_env
    _log="${KIPI_STATE_DIR:-$HOME/.config/kipi}/fleet-run.log"; mkdir -p "$(dirname "$_log")" 2>/dev/null || _log=/dev/null
    # The review goes to stdout, the seat's own words to the log. When it gave no review they go
    # to the caller too: "exit 75" alone hid a refused request on 2026-12-24 (ASK-7844).
    { _err="$(python3 "$HERE/bedrock_review.py" review --model "$id" --prompt-file "$PROMPT_FILE" ${CONTEXT_DIR:+--context-dir "$CONTEXT_DIR"} ${TREE:+--tree "$TREE"} 2>&1 >&3)"; rc=$?; } 3>&1
    [ -n "$_err" ] && printf '%s\n' "$_err" >> "$_log"
    seat_says "$MODEL" "$rc" "$(printf '%s\n' "$_err" | grep '^bedrock_review: ' | tail -1)"
    [ "$rc" = 75 ] && { printf '%s\n' "$_err" >&2; unreachable "$id gave no review (bedrock_review.py exit 75)"; }
    exit "$rc"
    ;;
  review:codex:primary|review:codex:secondary)
    home="$(codex_login_home "${MODEL#codex:}")" || exit $?
    [ -n "$ROOT" ] && [ -n "$CODEX_MODEL" ] && [ $# -ge 1 ] || die "codex review needs --root, --codex-model and a prompt"
    # The caller's sandbox reaches codex (pr-review-agent.sh CODEX_SANDBOX, pinned by
    # test-review-blocked-verdict.sh); only these words are accepted, so the flag cannot
    # smuggle a network grant or another option in. CODEX_HOME picks the account.
    case "$SANDBOX" in
      "-s read-only"|"-s workspace-write") read -r -a box <<<"$SANDBOX" ;;
      scratch)   # reads as before, no network, writes in $TMPDIR and nowhere else
        t="$(cd "${TMPDIR:-/nonexistent}" 2>/dev/null && pwd -P)"
        # A temp folder that holds the checkout or the home folder would open them.
        case "$t" in ""|/|*[\"\\]*) t="" ;; esac
        case "$(cd "$ROOT" && pwd -P)/ $(cd "$HOME" && pwd -P)/" in *"$t/"*) t="" ;; esac
        case "$t/" in "$(cd "$ROOT" && pwd -P)"/*) t="" ;; esac   # nor may it lie in the checkout
        [ -n "$t" ] || die "--sandbox scratch needs a TMPDIR of its own, got '${TMPDIR:-}'"
        box=(-c 'default_permissions="review"' -c "permissions.review.filesystem={\":root\"=\"read\",\"$t\"=\"write\"}"
             -c 'permissions.review.network={enabled=false}') ;;
      *) die "--sandbox must be 'scratch', '-s read-only' or '-s workspace-write', got '$SANDBOX'" ;;
    esac
    why="$(seat_down ask "$MODEL" "$CODEX_MODEL")" && { echo "fleet-run: $MODEL skipped, $why" >&2; exit 77; }
    CODEX_HOME="$home" exec "$CODEX" exec --ignore-user-config --skip-git-repo-check "${box[@]}" --model "$CODEX_MODEL" -C "$ROOT" "$1"
    ;;
  # The worker's link names its login (ASK-3817). The bare form used whatever ~/.codex held,
  # so a first login with no credits read as "Codex is down" while the second one answered.
  codex-exec:codex:primary|codex-exec:codex:secondary)
    home="$(codex_login_home "${MODEL#codex:}")" || exit $?
    why="$(seat_down look "$MODEL" default)" && { echo "fleet-run: $MODEL skipped, $why" >&2; exit 77; }
    CODEX_HOME="$home" exec "$CODEX" exec "$@"
    ;;
  codex-exec:)
    exec "$CODEX" exec "$@"
    ;;
  *)
    die "no route for verb '$verb' model '$MODEL' (expected build|review|ask with bedrock:<id> or codex:<acct>, or codex-exec)"
    ;;
esac
