#!/usr/bin/env bash
# fleet-run.sh -- the one door for every NON-Claude model a fleet build or review
# launches (RULE-2026-12-19-ROUTE, ASK-7393). fleet-claude.sh stays the door for
# Claude; this is its sibling for Bedrock (Ergo, Kimi) and the two Codex logins.
#
#   fleet-run.sh build  --model bedrock:<id> --dir <tree> -- <prompt>
#   fleet-run.sh review --model bedrock:<id> --prompt-file <f> [--context-dir <d>]
#   fleet-run.sh review --model codex:<primary|secondary> --root <dir> --codex-model <m> -- <prompt>
#   fleet-run.sh codex-exec -- <codex exec args...>          (the worker's Codex runner)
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
#   75  Bedrock unreachable. stdout is EXACTLY the line `bedrock is unreachable`,
#       which env-failure-lib.sh's ENV_MARKERS reads as the machine refusing, so
#       the worker HOLDS the ticket instead of charging it an attempt. Never a
#       silent fall back to Opus: the founder's goal is fewer Claude tokens, and a
#       loud hold is visible where a quiet Opus build is not (plan, Patterns).
#   76  the Codex login is not provisioned on this machine (no auth.json in its
#       home). The review chain skips to the next link; it is not an outage.
#   other  the model's own failure, passed through.
#
# Test seams: KIPI_OPENCODE_BIN, KIPI_CODEX_BIN, KIPI_BEDROCK_PROBE (a command that
# exits 0 for reachable). The probe costs one tiny Converse call (about 1 s).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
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

verb="${1:-}"; shift || true
MODEL=""; DIR=""; PROMPT_FILE=""; CONTEXT_DIR=""; ROOT=""; CODEX_MODEL=""; SANDBOX="-s read-only"
while [ $# -gt 0 ]; do
  case "$1" in
    --model) MODEL="${2:-}"; shift 2 ;;
    --dir) DIR="${2:-}"; shift 2 ;;
    --prompt-file) PROMPT_FILE="${2:-}"; shift 2 ;;
    --context-dir) CONTEXT_DIR="${2:-}"; shift 2 ;;
    --root) ROOT="${2:-}"; shift 2 ;;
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
    probe "$id" || unreachable "$id did not answer a probe on profile $AWS_PROFILE/$AWS_REGION; the ticket is held, not built on Claude"
    # --auto: headless, no permission prompts (proven 2026-12-19, opencode 1.19.5;
    # there is no --standalone flag). Plain text out, not --format json, so the
    # worker's log and its environmental classifier read the same bytes as before.
    exec "$OPENCODE" run -m "amazon-bedrock/$id" --auto --dir "$DIR" "$1"
    ;;
  review:bedrock:*)
    id="${MODEL#bedrock:}"
    [ -n "$PROMPT_FILE" ] && [ -f "$PROMPT_FILE" ] || die "review needs --prompt-file <file>"
    bedrock_env
    _log="${KIPI_STATE_DIR:-$HOME/.config/kipi}/fleet-run.log"; mkdir -p "$(dirname "$_log")" 2>/dev/null || _log=/dev/null
    python3 "$HERE/bedrock_review.py" review --model "$id" --prompt-file "$PROMPT_FILE" ${CONTEXT_DIR:+--context-dir "$CONTEXT_DIR"} 2>>"$_log"
    rc=$?
    [ "$rc" = 75 ] && unreachable "$id gave no review (bedrock_review.py exit 75)"
    exit "$rc"
    ;;
  review:codex:primary|review:codex:secondary)
    acct="${MODEL#codex:}"
    home="$(python3 "$HERE/model_route.py" codex-home "$acct")" || die "no routes.codex_homes.$acct row"
    # A presence test, never a read: the login file is a credential.
    if [ ! -f "$home/auth.json" ]; then
      echo "fleet-run: codex $acct login not provisioned here ($home has no auth.json); skipping this link" >&2
      exit 76
    fi
    [ -n "$ROOT" ] && [ -n "$CODEX_MODEL" ] && [ $# -ge 1 ] || die "codex review needs --root, --codex-model and a prompt"
    # The caller's sandbox reaches codex (pr-review-agent.sh CODEX_SANDBOX, pinned by
    # test-review-blocked-verdict.sh); only "-s <mode>" is accepted, so the flag cannot
    # smuggle a network grant or another option in. CODEX_HOME picks the account.
    case "$SANDBOX" in "-s read-only"|"-s workspace-write") ;; *) die "--sandbox must be '-s read-only' or '-s workspace-write', got '$SANDBOX'" ;; esac
    # shellcheck disable=SC2086  # "-s <mode>" is two words on purpose
    CODEX_HOME="$home" exec "$CODEX" exec --ignore-user-config --skip-git-repo-check $SANDBOX --model "$CODEX_MODEL" -C "$ROOT" "$1"
    ;;
  codex-exec:)
    exec "$CODEX" exec "$@"
    ;;
  *)
    die "no route for verb '$verb' model '$MODEL' (expected build|review with bedrock:<id> or codex:<acct>, or codex-exec)"
    ;;
esac
