#!/usr/bin/env bash
# ONE ANSWER TO "WHOSE FAILURE IS THIS" (ASK-873, factored for ASK-869).
#
# An exhausted account, an expired credential or a logged-out CLI is a property
# of the MACHINE. It is identical for every issue or instance the caller has not
# reached yet, so charging it to the work item is a category error, and any
# ledger that records the charge makes the error permanent.
# `.claude/rules/self-healing-retry.md` step 5 already states the rule:
# environmental failures stop on attempt 1 and surface immediately, because
# retrying logic cannot fix an environment.
#
# WHY A SOURCED LIB AND NOT A SECOND COPY. ASK-869 (PR #198) landed this same
# detector inline in open-loops-heartbeat.sh, and ASK-873's DoR is explicit that
# two detectors with two patterns is the defect again: the day one pattern is
# widened and the other is not, the two halves of the fleet disagree about what
# an outage looks like. Same convention as pr-verdict-lib.sh and
# repo-slug-lib.sh -- one derivation, sourced by every consumer. ASK-869 can
# adopt it by replacing its inline block with a `.` of this file; nothing here
# depends on the worker.
#
# DERIVED FROM WHAT THE LOG ACTUALLY CARRIED, not from what an exhausted CLI
# might plausibly print. The observed line, 2026-08-15, once per failing run:
#   You've hit your weekly limit - resets Aug 18 at 2pm (America/Los_Angeles)
# The auth siblings are here because they are the same CLASS -- the runner
# cannot run at all, and no work item can fix that for another -- but the match
# stays narrow on purpose. A loose pattern silently converts an ordinary
# per-issue failure into a fleet-wide halt, which is worse than the noise it
# replaces: the loop would stop on one issue's ordinary bad day.
#
# THE MARKER MUST BE THE WHOLE LINE, NOT MERELY ITS START. Start-anchoring alone
# was the first attempt and it was wrong, because every marker below is also a
# legal opening for an ordinary English sentence. An agent that FIXES auth
# handling writes, at the left margin of its summary:
#   Invalid API key handling is now covered by regression tests.
# A start-anchored detector reads that success report as the machine being dead.
# That is the worst failure this file can have: a false halt stops the whole
# dispatcher on a HEALTHY runner, charges nobody, and -- because no attempt is
# recorded -- the redrive feeds the same issue back into the same false halt
# forever. Measured on PR #200's review: three ordinary sentences halted.
#
# The discriminator is not WHERE the marker sits but whether the line is the
# runner's ENTIRE utterance. The machine says its piece and stops; agent prose
# continues past the marker into more sentence. So the line must END at the
# marker, allowing only a SEPARATOR-LED tail (`- resets Aug 18 ...`,
# `· Please run /login`) plus a bare final period. A separator alone does NOT
# make the tail the machine's -- prose uses a dash to continue a clause all the
# time, which is round 4 below; the tail body is what decides. Otherwise a tail
# that resumes with a word is prose. Same shape as ASK-747: content that MENTIONS a
# marker is not the marker being raised.
#
# AND THE MARKER MUST BE THE WHOLE OUTPUT, NOT MERELY A LINE OF IT. Whole-line
# anchoring was the second attempt and it was still wrong, for the same reason
# one layer up. An agent WORKING on auth quotes a marker on a line of its own --
# in a fenced block, a diff, a test name, a bullet -- inside an otherwise
# ordinary multi-line report:
#   Implemented auth handling and added this regression fixture:
#   ```text
#   Invalid API key
#   ```
#   All tests pass.
# Matching any ONE line of a long transcript reads that report as the machine
# being dead. Measured on PR #200's review round 2.
#
# The runner's whole utterance is the whole OUTPUT. The machine says its piece
# and stops: on 2026-08-15 `claude -p` printed the limit line and nothing else.
# An agent that produced a transcript is, by the existence of the transcript, a
# runner that ran -- whatever it quoted inside it. So EVERY non-blank line must
# be the machine's, not just one. Blank lines are formatting, not a second
# utterance, and are not counted on either side.
#
# THIS ERRS TOWARD MISSING AN OUTAGE, DELIBERATELY, at both layers. If the CLI
# someday pads a marker with an unseen word-led tail, or prints one ordinary
# line alongside it, the run degrades to the OLD behaviour -- one issue charged
# one attempt -- which is recoverable and visible. A false halt is not: it stops
# work that could have run, charges nobody, and because no attempt is recorded
# the redrive feeds the same issue back into the same false halt forever. Widen
# this only from output an actual log carried, and add that output to the
# fixture table in test-worker-env-halt.sh.
#
# Leading whitespace is tolerated (up to 3) because the CLI pads some of these;
# an indented quote inside agent prose does not reach that far left.
# `bedrock is unreachable` is fleet-run.sh's whole stdout on its exit 75
# (RULE-2026-12-19-ROUTE, ASK-7393): Bedrock not answering is the machine
# refusing, so the worker holds the ticket rather than charging an attempt.
ENV_MARKERS="bedrock is unreachable|error: undefined: the model returned the following errors: the provided request is not valid|(you've |you have )?hit your (weekly|usage|session|[0-9]{1,3}-hour) limit|usage limit reached|credit balance is too low|invalid api key|authentication_error|please run /login|api error: 529 overloaded(\. this is a server-side issue, usually temporary[[:space:]]*(—|–|-{1,2})[[:space:]]*try again in a moment\. if it persists, check https://status\.claude\.com\.?)?"
# The Ergo request rejection, added 2026-12-21 (ASK-7748) from the real worker
# log. From 16:18Z every Ergo build through OpenCode printed one line and exited
# 1 inside 5 to 16 s:
#   Error: undefined: The model returned the following errors: The provided request is not valid
# It reproduced with the prompt "Reply ok" in an empty directory while the
# Converse probe answered, so it is the route refusing, not the ticket. Each of
# 12 runs was charged to its ticket and converge stopped at a bare exit-7 with no
# reason, twice for ASK-7489, 7604 and 7614. Only this exact sentence is
# admitted; "the model returned the following errors" alone also covers per-
# request errors such as an over-long input, which would halt the fleet on one
# ticket forever.
# The 529 line, added 2026-09-23 (ASK-2009) from the real worker log: on
# 2026-08-18 three runs printed ONE line that begins
#   API Error: 529 Overloaded. This is a server-side issue, usually temporary
# and continues on the same line, after an em dash, with "try again in a
# moment" and a status-page link (the captured fixture carries it verbatim).
# Each was charged to its issue. The provider was overloaded; the issue was
# fine. Only the CLI's own sentence is admitted after the status, never prose:
# the round-8 version ended in `.*`, which let one line of agent prose that
# QUOTED the 529 read as the machine refusing and halt the dispatcher (PR #421
# round 11, minor). The sentence is now spelled out to its last character.

# THE CLI'S OWN HOOK NOISE IS NOT AN UTTERANCE (ASK-2009). On 2026-09-19 a run
# printed the limit line and then two lines the CLI writes when it tears a
# session down mid-refusal:
#   SessionEnd hook [python3 ".../session-end-llma.py"] failed: Hook cancelled
# Counted as spoken lines, they made a real outage read as an agent that ran,
# and ASK-535 was charged. The pattern is that exact shape and nothing looser:
# the same log also carries an agent sentence that STARTS "SessionStart hook
# path makes zero network calls", which is prose and must keep counting.
# Widened from SessionEnd alone to the CLI's hook EVENTS (PR #421 round 2): a
# limit line beside a Stop-hook cancellation is the same refusal. Still the
# exact line shape -- `<Event> hook [<cmd>] failed: Hook cancelled` -- so no
# sentence an agent writes can pass for it.
# Up to 3 leading spaces, the same tolerance ENV_LINE_RE gives the marker
# (PR #421 round 3): an indented teardown line must not sink a real outage.
# And the CLI's untrusted-workspace preamble (PR #421 round 16, minor): 22 times
# in the worker log, e.g. ASK-757's window in limit-charges-2026-09-23.json. It
# is the CLI's own sentence, anchored from its first word, never an agent's.
# The critical-ticket plan notice (fleet_api_key.cmd_exec) is the helper's own line, exact
# shape only: it lands in a review's 2>&1 capture before the model speaks, and one extra line
# turned a logged-out plan into "an unusable review" (PR #875 round 2).
# OpenCode's own lines around that refusal (ASK-7748): its `> build · <model>`
# banner and the usage breaker's DRY line on stderr. Exact shapes only; colour
# codes are stripped before any of this is read (env_strip_ansi below).
ENV_NOISE_RE='^[[:space:]]{0,3}((SessionEnd|SessionStart|Stop|SubagentStop|PreCompact|Notification|UserPromptSubmit|PreToolUse|PostToolUse) hook \[.*\] failed: Hook cancelled|Ignoring [0-9]+ permissions\.allow entries from [^:]+: this workspace has not been trusted\. .*|fleet_api_key: critical ticket [A-Z]+-[0-9]+ -- this run bills the PLAN, not the API credit \(founder 2026-11-24\)|> (build|plan) · [A-Za-z0-9._:/-]+|usage_breaker: DRY check -- [a-z_-]+ would [a-z_-]+ \(.*\)\. Nothing recorded, nothing paged\.)[[:space:]]*$'

# AND THE SEPARATOR MUST LEAD SOMEWHERE THE MACHINE GOES. Allowing a separator
# plus ANYTHING was the third attempt and it was wrong for the same reason as the
# first two, one layer further out: the tail exemption that admits the machine's
# own line is also the commonest way English continues a clause. A dash after a
# noun phrase is an ordinary summary bullet:
#   Invalid API key - fixed by adding a retry with backoff.
#   usage limit reached - added a regression test for the reset path.
# Both are agent SUCCESS reports and both halted the fleet. Measured on PR #200's
# review round 4; four shapes, including a markdown table row, whose `|` is in
# the separator class.
#
# The exemption exists for exactly two tails an actual log carried, so it admits
# exactly those two shapes and no third:
#   - resets Aug 18 at 2pm (America/Los_Angeles)   -> a `resets ...` clause
#   · Please run /login                            -> a SECOND marker
# A tail that resumes with any other word is prose. `resets` is matched word-led
# rather than by date shape on purpose: the CLI has already varied the clause
# ("resets at 2pm", "resets in 3 hours") and pinning a format would break on the
# next wording, which is the missing-an-outage direction but needlessly.
#
# Kept as one string so is_environmental and environmental_reason cannot drift: a
# reason computed from a looser pattern than the decision would page with an
# empty "why", and a tighter one would page with none at all.
# `.*` and not `[^\n]*` inside the reset clause: in an ERE bracket `\n` is the
# two literal characters, so `[^\n]*` excludes every tail containing the LETTER
# n -- which silently un-matched "- resets Aug 18 ... (America/Los_Angeles)".
# grep is line-oriented, so `.` is already newline-safe here.
ENV_TAIL_BODY="resets[[:space:]].*|$ENV_MARKERS"
ENV_LINE_TAIL="([[:space:]]*([-|]|·|–|—)[[:space:]]*($ENV_TAIL_BODY))?[[:space:]]*[.!]?[[:space:]]*"

# ONE regex, built once, used by the counter and by the reason. Two spellings of
# "is this the machine's line" is the drift this whole file exists to prevent.
ENV_LINE_RE="^[[:space:]]{0,3}($ENV_MARKERS)$ENV_LINE_TAIL\$"

# COLOUR CODES ARE NOT WORDS (ASK-7748). OpenCode paints its Error line and its
# banner with ANSI escapes, so the real refusal read as ESC[91mESC[1mError: ...
# and no anchored marker could match it. Stripped before every read below; a
# `claude -p` run prints none, so its bytes are unchanged.
env_strip_ansi() {  # env_strip_ansi <text> -> the text without CSI escapes
  printf '%s' "${1:-}" | sed $'s/\033\\[[0-9;]*[A-Za-z]//g'
}

is_environmental() {  # is_environmental <runner-output> -> 0 when the MACHINE refused
  local payload spoken machine
  payload="$(env_strip_ansi "${1:-}")"
  # The CLI's own session-teardown lines are dropped first: they are neither the
  # agent speaking nor the machine refusing (see ENV_NOISE_RE).
  payload="$(printf '%s\n' "$payload" | grep -vE "$ENV_NOISE_RE" 2>/dev/null)" || true
  # Non-blank lines the runner emitted, and how many of them were the machine's.
  # Equality is the test: one ordinary line among them means an agent ran and
  # merely QUOTED a marker, which is not an outage.
  spoken="$(printf '%s' "$payload" | grep -c '[^[:space:]]' 2>/dev/null)" || true
  machine="$(printf '%s' "$payload" | grep -ciE "$ENV_LINE_RE" 2>/dev/null)" || true
  [ "${spoken:-0}" -ge 1 ] && [ "${machine:-0}" -eq "${spoken:-0}" ]
}

environmental_reason() {  # environmental_reason <runner-output> -> one line, <=120 chars
  env_strip_ansi "${1:-}" \
    | grep -iE "$ENV_LINE_RE" \
    | head -1 | tr -d '\n' | cut -c1-120
}

# THE MARKER ALONE, NEVER ITS TAIL (ASK-3980). For output a model could have
# written: a SUCCESSFUL `claude -p` exit, whose bytes an issue body can steer
# through the prompt. The tail after a marker is matched word-led on purpose
# (`resets .*`, see ENV_TAIL_BODY), so it is free text; the marker is the closed
# vocabulary in ENV_MARKERS. Every consumer that files a reason onto a ticket,
# a page or a PR files this one; the whole line goes to that consumer's own log:
#   linear-dor-drafter.py   rc 0 only; a failed exit keeps the CLI line (ASK-3980)
#   linear-worker.sh        both exits: a timeout kill is non-zero too (ASK-3981)
#   open-loops-heartbeat.sh failed exits, the only ones it reads (ASK-3981)
#   linear-worker.sh Codex  codex_env_marker on the page and the ticket note; the
#                           whole line goes to the worker log (ASK-3988)
#   pr-review-agent.sh      prints to its own stderr only, never to a ticket, so
#                           it keeps the whole line. The `-hour` alternative is bounded to 1 to 3 digits
# (the real shape is "5-hour"): unbounded, it let a model answer put a long digit
# run into the marker that reaches Linear (PR #640 round 2).
environmental_marker() {  # environmental_marker <runner-output> -> the marker only
  env_strip_ansi "${1:-}" \
    | grep -iE "$ENV_LINE_RE" \
    | head -1 | grep -oiE "$ENV_MARKERS" | head -1 | tr -d '\n' | cut -c1-120
}

# A COMMIT REFUSAL IS NOT THE RUNNER'S WHOLE UTTERANCE (ASK-7565). The hook's
# output is captured from git itself, or found inside a runner transcript, and it
# carries many ordinary lines: the banner, a line per check, and the summary. The
# whole-output rule above therefore cannot see it. This is the narrow exception:
# the lefthook summary line for the linear-identity check's founder fallback,
# matched as the WHOLE line (up to 3 leading spaces, the same tolerance as
# ENV_LINE_RE, and an optional timing tail), never as a substring a sentence can
# continue.
COMMIT_ENV_LINE_RE='^[[:space:]]{0,3}🥊[[:space:]]+linear-identity: Linear writes would be recorded as the founder, not Sana\. Run: python3 automation/check_linear_identity\.py([[:space:]]+\([0-9]+([.][0-9]+)? seconds\))?[[:space:]]*$'
COMMIT_ENV_MARKER='linear-identity: Linear writes would be recorded as the founder, not Sana'
# A runner transcript is not captured from git, so a line inside one must also
# carry lefthook's own structure: the real 2026-12-20 refusal had the summary
# line and the banner. Without one of those, a report that merely quotes the
# sentence stays the issue's, which is the whole-output rule's false-halt guard.
COMMIT_ENV_STRUCTURE_RE='^[[:space:]]{0,3}(│ 🥊 lefthook v.*hook: (pre-commit|commit-msg) │|summary: \(done in [0-9]+([.][0-9]+)? seconds\))[[:space:]]*$'

commit_refusal_env_reason() {  # commit_refusal_env_reason <commit-output> -> the line; 0 when the machine's identity refused
  local line
  line="$(env_strip_ansi "${1:-}" | grep -E -m1 "$COMMIT_ENV_LINE_RE")" || return 1
  [ -n "$line" ] || return 1
  printf '%s' "$line" | tr -d '\n' | cut -c1-160
}

is_environmental_commit_refusal() {  # is_environmental_commit_refusal <commit-output> -> 0 when the machine's identity refused
  commit_refusal_env_reason "${1:-}" >/dev/null
}

commit_refusal_env_marker() {  # commit_refusal_env_marker <commit-output> -> the closed phrase only
  is_environmental_commit_refusal "${1:-}" || return 1
  printf '%s' "$COMMIT_ENV_MARKER"
}

runner_commit_refusal_env_reason() {  # runner_commit_refusal_env_reason <runner-output> -> the line; 0 only as a commit refusal, not a quote
  local payload spoken machine
  payload="$(env_strip_ansi "${1:-}")"
  # Inside a transcript, lefthook's own summary/banner is the proof. A runner
  # that printed ONLY the refusal line is also the machine: a bare line has no
  # report around it to be a quote from.
  if printf '%s\n' "$payload" | grep -qE "$COMMIT_ENV_STRUCTURE_RE"; then
    commit_refusal_env_reason "$payload"
    return
  fi
  spoken="$(printf '%s' "$payload" | grep -c '[^[:space:]]' 2>/dev/null)"
  machine="$(printf '%s' "$payload" | grep -cE "$COMMIT_ENV_LINE_RE" 2>/dev/null)"
  [ "${spoken:-0}" -ge 1 ] && [ "${machine:-0}" -eq "${spoken:-0}" ] || return 1
  commit_refusal_env_reason "$payload"
}

is_runner_commit_refusal() {  # is_runner_commit_refusal <runner-output> -> 0 only as a commit refusal, not a quote
  runner_commit_refusal_env_reason "${1:-}" >/dev/null
}

# ---------------------------------------------------------------------------
# CODEX PRINTS A TRANSCRIPT, NOT A REFUSAL (PR #421 round 8, major)
# ---------------------------------------------------------------------------
# `codex exec` never prints its outage alone. Every real one in the worker log
# is a banner, the echoed prompt and hook lines, then `ERROR: <reason>` and
# exit 1, sometimes followed by its own "tokens used" / "<count>" trailer when
# the credits ran out mid-run. The every-line rule above can never match that,
# so the Codex branch parked the issue blocked:capability for a condition of
# the machine: 17 of the 44 real worker handoffs to Codex (fixture
# codex-outages-2026-09-23.json), two outage wordings, one of which ("Your
# workspace is out of credits") no marker covered at all.
#
# So Codex gets its own rule, read from the END of the transcript, where only
# Codex itself writes: the run failed (rc != 0), and after dropping blank lines
# and the token trailer, the last lines are Codex's own `ERROR:` lines and every
# one of them names an outage. The echoed prompt and anything the model said sit
# ABOVE that block, so a quoted limit line there cannot pass; an `ERROR:` line
# that is not an outage (the real "file or directory not found" in the fixture)
# fails the every-line half. Anchored at column 0 because that is where Codex
# prints it.
CODEX_OUTAGE_MARKERS="$ENV_MARKERS|your workspace is out of credits"

codex_outage_reason() {  # codex_outage_reason <codex-output> <rc> -> the line; 0 when the MACHINE refused
  local out="${1:-}" rc="${2:-0}"
  [ "$rc" != "0" ] || return 1
  printf '%s\n' "$out" | CODEX_RE="^error: ($CODEX_OUTAGE_MARKERS)" awk '
    { line[NR] = $0 }
    END {
      re = ENVIRON["CODEX_RE"]; n = NR
      while (n > 0 && line[n] ~ /^[[:space:]]*$/) n--
      if (n > 1 && line[n] ~ /^[0-9][0-9,]*$/ && line[n-1] == "tokens used") n -= 2
      while (n > 0 && line[n] ~ /^[[:space:]]*$/) n--
      k = n; seen = 0
      while (k > 0 && line[k] ~ /^ERROR: /) {
        if (tolower(line[k]) !~ re) exit 1
        seen = 1; k--
      }
      if (!seen) exit 1
      # WHO WAS SPEAKING above the block (PR #421 round 9, minor). Codex marks
      # every event with a header line: "user" (the echoed prompt), "codex" (the
      # model), "thinking", "exec" (a command and its output), "hook: <Event>".
      # The nearest header above the ERROR block must be the prompt or a hook,
      # as in every real outage in the fixture. Under "codex" or "exec" the
      # ERROR lines are the model or a command talking, and a quoted limit line
      # there is not the machine refusing. No header at all is read as Codex.
      for (j = k; j > 0; j--) {
        if (line[j] ~ /^(user|codex|thinking|exec)$/ || line[j] ~ /^hook: [A-Za-z]+( Completed)?$/) {
          if (line[j] == "codex" || line[j] == "thinking" || line[j] == "exec") exit 1
          break
        }
      }
      print substr(line[n], 1, 120)
      exit 0
    }'
}

# THE MARKER ALONE, FOR CODEX TOO (ASK-3988, sp-762d494b). codex_outage_reason
# prints Codex's own last ERROR line, and the text after the marker on that line
# is whatever the run printed there (a token, a path). What reaches a page or a
# ticket is the closed vocabulary only, as environmental_marker does for the
# first runner.
codex_outage_marker() {  # codex_outage_marker <codex-output> <rc> -> the marker only; 0 when the MACHINE refused
  local line
  line="$(codex_outage_reason "${1:-}" "${2:-0}")" || return 1
  printf '%s' "$line" | grep -oiE "$CODEX_OUTAGE_MARKERS" | head -1 | tr -d '\n' | cut -c1-120
  return 0
}

# THE ONE DECISION the Codex branch calls, so a replay of the fixture and the
# worker cannot disagree. A runner that prints a bare limit line (the shape
# the other runner uses) still reads as an outage through the first half.
codex_env_reason() {  # codex_env_reason <codex-output> <rc> -> the line; 0 when the MACHINE refused
  if is_environmental "${1:-}"; then
    environmental_reason "${1:-}"
    return 0
  fi
  codex_outage_reason "${1:-}" "${2:-0}"
}

# The same decision, answered with the marker only: what the Codex branch files.
codex_env_marker() {  # codex_env_marker <codex-output> <rc> -> the marker only; 0 when the MACHINE refused
  if is_environmental "${1:-}"; then
    environmental_marker "${1:-}"
    return 0
  fi
  codex_outage_marker "${1:-}" "${2:-0}"
}

# ---------------------------------------------------------------------------
# ONE PAGE PER CONDITION, NOT ONE PER PROCESS (Codex round 5 on PR #200, major)
# ---------------------------------------------------------------------------
# Everything above answers WHOSE failure it is. This answers HOW MANY TIMES the
# answer gets said out loud, and it belongs in the same file because it is the
# same category error one layer out.
#
# The caller already promised "one machine-wide condition, one ticket" and kept
# it PER RUN, which is the wrong unit for a fact that is a property of the
# machine. Every process on that machine meets the identical condition:
#   * concurrent workers are supported (that is what the per-worktree claim lock
#     exists for, and it is why the halt marker and the run-output file above had
#     to become per-pid in round 3) -- so two of them halt on one exhausted
#     account and file two identical tickets a human then diffs at 3am;
#   * and at a 15-minute launchd tick, the measured six-hour outage of 2026-08-15
#     was twenty-four halted runs, so "one per run" is twenty-four pages for one
#     fact. That is exactly the cry-wolf shape founder-notifications.md names as
#     the thing that teaches the reader to mute the channel.
#
# So the claim is deliberately NOT per-pid, unlike the two files above. Those had
# to be private because they carry THIS RUN's state; this one has to be shared
# because it carries the MACHINE's, and $STATE_DIR is the scope both halves of
# that sentence already agree on.
#
# `mkdir` IS the atomicity, and it is the whole reason this is not a plain file.
# It is one syscall that either creates the directory or fails because it exists,
# with no window in between. A `[ -f ] && : > file` claim has exactly that window,
# and two workers hitting the same outage inside it both read "unclaimed" and both
# page -- the defect, reproduced rather than fixed. Eight racing subshells in
# test-worker-env-halt.sh pin that exactly one wins.
# EXCEPT WHERE mkdir IS NOT THAT SYSCALL (ASK-3968). On Ubuntu 26.04 the mkdir
# binary is uutils coreutils: it checks for the path, then calls mkdir(2), and an
# EEXIST that arrives INSIDE that check-then-create window is reported as success.
# A path that already existed at the check is still refused (measured: 23 to 34
# bad trials of 300, not 300 of 300). So two racers that both pass the check can
# both exit 0. Nothing here may rely on which case occurs: the race is settled by
# the holder below, which bash creates with O_EXCL, and the takeover runs from
# either side (test-worker-env-halt.sh H2 and H4 make the window permanent, the
# worst case).
#
# NO STATE DIR MEANS PAGE. A caller that passes nothing gets a claim, because the
# failure direction here matters: a missing page for a real outage is silence a
# human cannot detect, and a duplicate page is noise they can.
ENV_ALERT_CLAIM_NAME="env-alert.claim"

# AN OPTIONAL MAX AGE, for a claim its release may never reach (PR #421 rounds
# 8 and 12). The Codex claim is released only by a run that REACHES Codex, which
# happens only on a rare capability refusal. The main claim is released only by
# a run that hears the runner answer, and a queue that stays empty after an
# outage never does. Either way a claim from an outage long over stayed held and
# the next outage paged nobody. With a max age, a claim older than that is taken
# over; the worker passes a day for both.
# The takeover is a rename, which exactly one racer can win, then the same mkdir
# as a fresh claim. See _env_claim_older_than for a holder with no epoch.
#
# HOW OLD IS A CLAIM (PR #421 round 10, minor). The epoch in the holder, and
# when there is none -- a holder write that failed, or a run killed between the
# mkdir and the write -- the claim directory's own mtime, which is when it was
# made. Never "no epoch means forever" (the round-8 version): that failed
# CLOSED, a claim nobody could take over and a hold nobody could lift, against
# this file's own rule that a missing page is the worse failure. And never "no
# epoch means expired" either: a racer that reads the holder in the instant
# between another run's mkdir and its write would take over a fresh claim and
# page twice. `find -mmin` is the one age test BSD and GNU find agree on.
_env_claim_older_than() {  # _env_claim_older_than <claim-dir> <max-age-seconds> -> 0 when older
  local claim="$1" max_age="$2" held_at
  held_at="$(sed -n 's/.*epoch=\([0-9][0-9]*\).*/\1/p' "$claim/holder" 2>/dev/null | head -1)"
  if [ -n "$held_at" ]; then
    [ $(( $(date +%s) - held_at )) -gt "$max_age" ]
  else
    [ -n "$(find "$claim" -maxdepth 0 -mmin +$(( (max_age + 59) / 60 )) 2>/dev/null)" ]
  fi
}

_env_claim_takeover() {  # _env_claim_takeover <claim-dir> <max-age-seconds> -> 0 when THIS run made a fresh claim
  local claim="$1" max_age="$2" dead
    # A name nothing holds (PR #421 round 11, nit): mv onto an EXISTING
    # directory moves the claim inside it, the cleanup below misses, and the
    # litter stays. mktemp -u picks a free name on BSD and GNU alike.
    dead="$(mktemp -u "$claim.expired.XXXXXX")" || return 1
    mv "$claim" "$dead" 2>/dev/null || return 1
    # WHAT DID THE RENAME TAKE? (PR #421 round 13, minor) Two runs can both
    # read the old claim as expired. The first renames it and makes a fresh
    # one at the same path, and the second's mv then takes THAT fresh claim:
    # both paged. Only an expired claim may be taken over, so the moved
    # directory is checked again; anything younger goes back where it was and
    # this run stays quiet. If a third run has made a claim meanwhile, theirs
    # stands and the moved one is discarded.
    if ! _env_claim_older_than "$dead" "$max_age"; then
      if ! mv "$dead" "$claim" 2>/dev/null; then
        rm -f "$dead/holder" 2>/dev/null || true
        rmdir "$dead" 2>/dev/null || true
      fi
      return 1
    fi
    rm -f "$dead/holder" 2>/dev/null || true
    rmdir "$dead" 2>/dev/null || true
    mkdir "$claim" 2>/dev/null || return 1
}

_env_claim_write_holder() {  # _env_claim_write_holder <claim-dir> -> 0 when THIS run created the holder
  { ( set -C; printf 'pid=%s claimed_at=%s epoch=%s\n' "$$" \
      "$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null)" "$(date +%s)" > "$1/holder" ); } 2>/dev/null
}

env_alert_claim() {  # env_alert_claim <state-dir> [max-age-seconds] -> 0 when THIS process may page
  local state="${1:-}" max_age="${2:-}" claim
  [ -n "$state" ] || return 0
  mkdir -p "$state" 2>/dev/null || return 0
  claim="$state/$ENV_ALERT_CLAIM_NAME"
  if ! mkdir "$claim" 2>/dev/null; then
    [ -n "$max_age" ] || return 1
    _env_claim_older_than "$claim" "$max_age" || return 1
    _env_claim_takeover "$claim" "$max_age" || return 1
  fi
  # For the human reading $STATE_DIR later. The directory's existence is still
  # the protocol; only a caller that passed a max age reads the epoch back
  # (env_alert_claim above, env_alert_held below).
  # THE HOLDER IS ALSO THE TIE-BREAK (ASK-3968). It was a clobbering `>`, so
  # when uutils mkdir told two racers they had both made the claim, both wrote
  # a holder and both paged: H in test-worker-env-halt.sh went red on 7 of
  # about 74 validate runs on Ubuntu 26.04 (2026-11-01 to 11-08), and a copy of
  # H on that runner let 2 to 8 of the 8 racers win in 23 to 34 of 300 trials.
  # `set -C` makes the redirect an open(O_EXCL) done by bash
  # itself, so exactly one racer creates the holder, with no utility between
  # the claim and the kernel (the page_lock cure in kipi-dispatch.sh, ASK-3797).
  # A run that finds a holder already there LOST and stays quiet. A write that
  # failed with no holder left behind still pages: a missing page is the worse
  # failure, and the mtime fallback covers the lost epoch.
  # Braced so a failed redirect stays quiet too: if a racing takeover moved the
  # directory in this instant, the shell reports the open failure before a
  # trailing 2>/dev/null would apply.
  _env_claim_write_holder "$claim" && return 0
  # The write failed. Nothing standing means page (the fail-open rule above).
  [ -e "$claim/holder" ] || return 0
  # A holder stands, so this run lost -- UNLESS that holder is an expired claim a
  # mkdir which says yes over an existing directory let it reach (PR #633 round 1,
  # major). The takeover above hangs off mkdir's exit code, so under that mkdir it
  # never ran, and an expired claim would keep the next outage silent for good. The
  # same takeover runs here; a fresh holder (younger than max_age) still means lost.
  [ -n "$max_age" ] && _env_claim_older_than "$claim" "$max_age" || return 1
  _env_claim_takeover "$claim" "$max_age" || return 1
  _env_claim_write_holder "$claim" && return 0
  [ -e "$claim/holder" ] && return 1
  return 0
}

# THE RE-ARM, AND WITHOUT IT THIS IS A PERMANENT MUTE -- a worse failure than the
# duplicate it prevents, because the next outage weeks later would page nobody.
#
# There is no "the outage ended" event to subscribe to, so the release stands in
# for one: a caller that finished its work WITHOUT hitting an environmental
# failure has observed a working runner, and that observation is the state change.
# The page therefore fires on the healthy->down EDGE and the edge re-arms on the
# way back up, which is founder-notifications.md's "alert on state change, once"
# rather than a TTL guessed against a reset time the machine never tells us.
#
# A run killed mid-outage leaves the claim held, and that is correct: the outage
# is still on, so the next run should stay quiet. The claim comes off at the first
# run that hears the runner answer after recovery. A claim that outlives its
# outage (no run reached the runner since) would be silent: nothing else sees a
# halt, because kipi-dispatch.sh detaches converge and exits 0, so no launchd
# label ever carries the halt's exit 9 (PR #421 round 12). That is why the worker
# passes env_alert_claim a max age: past a day the claim is taken over and pages.
# IS THE CONDITION STILL ANNOUNCED? (PR #421 round 9, major) The Codex branch
# returns a capability-refused issue to the pool unlabelled during an outage,
# so every tick re-ran a paid Sana session on it only to reach the same dead
# Codex. The worker holds such an issue while this answers yes. Same epoch rule
# as env_alert_claim: past the max age the claim no longer counts as held, so
# the issue runs once more and the takeover there pages again.
env_alert_held() {  # env_alert_held <state-dir> [max-age-seconds] -> 0 while a live claim stands
  local claim="${1:-}/$ENV_ALERT_CLAIM_NAME" max_age="${2:-}"
  [ -n "${1:-}" ] && [ -d "$claim" ] || return 1
  [ -n "$max_age" ] || return 0
  ! _env_claim_older_than "$claim" "$max_age"
}

env_alert_release() {  # env_alert_release <state-dir>
  local state="${1:-}"
  [ -n "$state" ] || return 0
  rm -f "$state/$ENV_ALERT_CLAIM_NAME/holder" 2>/dev/null || true
  rmdir "$state/$ENV_ALERT_CLAIM_NAME" 2>/dev/null || true
  return 0
}

# THE SHAPE RULE, BESIDE THE TEXT RULE (ASK-7806). ENV_MARKERS knows only strings
# already seen, so each new machine fault charged tickets until its text was
# added: on 2026-12-21 Bedrock's "provided request is not valid" charged 18 runs
# between 16:21Z and the first HALTED line at 19:19Z, and a verify check that read
# the machine refused 3 tickets in 24h (cap-ladder.py: "fix the shared check, not
# the ticket"). One ticket's bad day does not repeat on two others inside an hour;
# a machine fault does. So the SAME no-PR fault on ENV_SHAPE_TICKETS different
# tickets inside ENV_SHAPE_WINDOW_S is the machine's, and the caller holds it the
# way it holds an allowlisted line: env_halt, no charge, one page.
ENV_SHAPE_TICKETS="${KIPI_ENV_SHAPE_TICKETS:-3}"
ENV_SHAPE_WINDOW_S="${KIPI_ENV_SHAPE_WINDOW_S:-3600}"
ENV_SHAPE_LOG_NAME="no-pr-fault-shape.tsv"

# fault_shape_key <ledger-why> -> the fault the shape rule counts, or "" for none.
# Only the two classes a machine can cause: a refused commit (keyed by the
# refusing checks of the FIRST refusal, the part before ", then") and a failed
# run (keyed by its exit code). A no-diff run is left out: "no change needed" is a
# real answer on many tickets at once (verification tickets), not an outage.
fault_shape_key() {
  local why="${1:-}"
  case "$why" in
    *"commit refused by "*)
      why="${why#*commit refused by }"; why="${why%%, then*}"
      printf 'commit-refused:%s' "$(printf '%s' "$why" | tr -cd 'A-Za-z0-9_.,() -' | cut -c1-80)" ;;
    "claude run failed rc="*)
      why="${why#claude run failed rc=}"; why="${why%%[!0-9]*}"
      # A KILLED RUN IS NOT A SHAPE (PR #1382 review, major). 143 and 137 are
      # SIGTERM and SIGKILL, which the worker's own wall clock sends: three slow
      # tickets in an hour are three slow tickets, and charging them is right.
      case "$why" in 143|137) return 0 ;; esac
      printf 'run-failed:rc=%s' "$(printf '%s' "$why" | cut -c1-5)" ;;
  esac
  return 0
}

# fault_shape_seen <state-dir> <issue> <key> [now-epoch] -> 0 when, counting this
# one, <key> covers ENV_SHAPE_TICKETS different issues inside the window.
# Records the event first. One line per append, so concurrent workers interleave
# whole lines; a read never needs a lock. Returns 1 on an empty key or state dir.
fault_shape_seen() {
  local state="${1:-}" issue="${2:-}" key="${3:-}" now="${4:-}" log n
  [ -n "$state" ] && [ -n "$issue" ] && [ -n "$key" ] || return 1
  [ -n "$now" ] || now="$(date +%s)"
  log="$state/$ENV_SHAPE_LOG_NAME"
  printf '%s\t%s\t%s\n' "$now" "$issue" "$key" >> "$log" 2>/dev/null || return 1
  n="$(tail -n 2000 "$log" 2>/dev/null | awk -F'\t' -v k="$key" -v since="$((now - ENV_SHAPE_WINDOW_S))" \
        '$3 == k && $1 >= since && !seen[$2]++ { c++ } END { print c + 0 }')"
  [ "${n:-0}" -ge "$ENV_SHAPE_TICKETS" ]
}
