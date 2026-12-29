#!/usr/bin/env python3
"""PreToolUse gate: refuse the two command shapes that BYPASS the merge machinery.

Pairs with: no skill. This is the executable half of a rule that existed only as
prose ("No `--admin`, ever") in four plan docs and nowhere in code.

WHY THIS EXISTS (measured 2026-08-14, ASK-TBD / sp-6dc1b64c)

    gh api repos/:owner/:repo/branches/main/protection
      required checks : ['validate', 'kipi/reviewer-approved']
      enforce_admins  : False
    gh api repos/:owner/:repo --jq .permissions
      {"admin": true, "push": true}      # the credential every agent holds

`enforce_admins:false` exempts an IDENTITY, not a check. So `gh pr merge --admin`
merged to main past BOTH required checks, and a probe of the only layer that could
have refused it (destructive-op-deny.sh) returned ALLOW for every push and merge
form while its own controls returned DENY. The rule against it was written down
four times and enforced zero times.

WHAT THIS DENIES, AND WHY IT IS ONLY THESE TWO

The founder's hard constraint is "I do not want to be the merge step - ever."
So this must not add an approval step to merging. It denies only the shapes that
route AROUND machinery that already works without a human:

    gh pr merge --auto ...   ALLOW  GitHub holds it until required checks pass.
                                    This is the path linear-worker.sh already uses.
    gh pr merge --admin ...  DENY   The only way to defeat kipi/reviewer-approved.
    git push <protected>     DENY   Skips the PR, so skips both required checks.
                                    Scoped to protected repos: a fleet-marker
                                    tree (q-system/) or the protected remote
                                    set. Elsewhere the checks do not exist, so
                                    the push is not a bypass (sp-9154c64d).
    everything else          ALLOW  not-applicable

The effect is to make the autonomous path the ONLY path, which is what the founder
asked for. A gate that denied every merge would stop the worker and get switched
off (destructive-op-deny.sh states that principle in its own comments; the
design-auto-invoke scar is a gate that was off protecting nothing).

WHY ARGV AND NOT THE RAW STRING

destructive-op-deny.sh deliberately matches raw command strings and accepts that it
fires on prose that merely QUOTES a banned command, because any parser that decides
"this string is only prose" is a new bypass surface on a hook guarding production
deletes. That trade is right for THAT hook and wrong for this one: the blast radius
here is a refused merge, not a deleted volume, and `--body "do not use --admin"` is
an ordinary thing to type. Its own comment names the fix it wanted -- "a payload
field carrying the parsed command WORDS rather than the raw string" -- so this gate
does the parse with shlex and matches tokens. A parse FAILURE falls back to the raw
string, so a malformed command cannot launder a bypass through a broken tokenizer.

WHY UNRESOLVABLE MEANS ALLOW

A deny is only correct when this can PROVE the target is a protected branch on a
GitHub remote. When the repo directory cannot be determined (a `cd $WORK/seed` whose
variable is script-local, a `-C` path that does not exist), it allows. Lesson
`a-hook-that-fails-closed-on-a-missing-script-blocks-the-fix-too`: a PreToolUse gate
whose failure mode is "block everything" also blocks the tools needed to repair it.
The residual hole is named in section 6 of the plan rather than papered over.

WHAT THIS GATE CANNOT DO, AND WHY IT IS NOT WORTH TRYING (round 6, measured)

    eval "git push origin main"                  ALLOW
    eval $CMD                                    ALLOW
    source /tmp/script.sh                        ALLOW
    echo "git push origin main" | bash           ALLOW
    python3 -c "import os; os.system(...)"       ALLOW
    `echo git` push origin main                  ALLOW

8 of 11 payload-executing constructs walk straight through, and `eval $CMD` is
the one that ends the argument: the command string does not exist until Bash
expands the variable, so NO amount of static analysis of the tool-call text can
see it. Deciding what an arbitrary shell string will execute is undecidable, and
the only way to close `eval` here would be to deny every eval, source, and
`| bash` -- which breaks ordinary work and gets the gate switched off.

So this gate is a FAST LOCAL SPEED BUMP, not the authority. It catches the
shapes an agent actually types, immediately, with an explanation. It does not
and cannot catch a determined bypass.

THE AUTHORITY BELONGS ON THE SERVER. `enforce_admins: true` on the protected
branch makes `--admin` fail at the GitHub API no matter how the command was
spelled, wrapped, evaled or generated. That is one setting, it cannot be evaded
by any shell trick, and it is the single-authority answer this file spent five
rounds approximating. Measured 2026-08-14: enforce_admins is currently false and
the agent credential is an admin, which is what makes `--admin` work at all.

Contract: PreToolUse hook JSON on stdin. Deny = permissionDecision JSON on stdout,
exit 0 (the same shape as destructive-op-deny.sh emit_deny). Allow = exit 0, silent.
Self-test: python3 test_merge_bypass_gate.py
"""

from __future__ import annotations

import time

_FIRST_LINE = time.monotonic()  # before the other imports: the runner's clock runs already

import concurrent.futures
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import traceback
from pathlib import Path

# Hardcoded, not queried. A PreToolUse hook runs on every Bash call under a 5s
# timeout; a network round-trip to read branch protection would make every command
# in the session wait on GitHub, and would fail open whenever the network is down.
# These are the two names the fleet actually protects.
PROTECTED_BRANCHES = {"main", "master"}

# The PUSH deny is scoped to repos that actually carry the PR machinery
# (required checks 'validate' + 'kipi/reviewer-approved'). Measured 2026-08-19
# (sp-9154c64d): the unscoped form blocked creating `main` on a brand-new
# personal repo (assafkip/adhd-output-style) that has no checks at all -- a
# refusal whose remedy ("let the machinery merge it") cannot exist there. A
# gate that fires where its own remedy is impossible teaches routing around
# gates. The MERGE side stays global on purpose: `--admin` is never the safe
# shape anywhere, and --auto costs nothing to type.
#
# TWO protected signals, either one denies (PR #226 review, major):
#   1. The FLEET MARKER: this hook ships to every kipi instance via
#      settings-template.json, and every instance carries q-system/ in its
#      root. A remote allowlist alone turned the deny off on all of them the
#      day it landed -- including instances with required checks and
#      enforce_admins:false, the exact scar configuration. The marker is
#      local, needs no enumeration, and cannot rot as instances are added.
#   2. The REMOTE SET: owner/name pairs for protected repos with no fleet
#      marker in the tree. Default assafkip/kipi-system; override via
#      MERGE_GATE_PROTECTED_REPOS (comma-separated), read per call so the
#      test suites can pin their own. Matching is case-folded and tolerates
#      a .git suffix (GitHub treats both as the same repo). An override that
#      is SET but yields no valid owner/name entry fails CLOSED -- the same
#      direction as the URL parser beside it.
# A GitHub URL whose owner/name cannot be parsed stays protected.
_DEFAULT_PROTECTED_REPOS = "assafkip/kipi-system"
_GH_URL_RE = re.compile(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


def _protected_set() -> frozenset[str] | None:
    """Normalized owner/name set, or None when an explicit override is all
    malformed (the fail-closed sentinel)."""
    raw = os.environ.get("MERGE_GATE_PROTECTED_REPOS")
    entries = (raw if raw is not None else _DEFAULT_PROTECTED_REPOS).split(",")
    valid = set()
    for entry in entries:
        e = entry.strip().lower().removesuffix(".git").strip("/")
        if e.count("/") == 1 and all(e.split("/")):
            valid.add(e)
    if raw is not None and not valid:
        return None
    return frozenset(valid)


def _repo_root(repo_dir: str) -> str:
    """The worktree root, so the fleet marker is checked where it lives.
    Checking the push CWD missed `cd <subdir> && git push` on every instance
    (PR #226 review round 2, major). Unresolvable -> the dir itself, and the
    remote-set check still applies behind it."""
    try:
        r = subprocess.run(["git", "-C", repo_dir, "rev-parse", "--show-toplevel"],
                           capture_output=True, text=True, timeout=3)
    except Exception:
        return repo_dir
    top = r.stdout.strip()
    return top if r.returncode == 0 and top else repo_dir


def _protected_repo(url: str, repo_dir: str) -> bool:
    if (Path(_repo_root(repo_dir)) / "q-system").is_dir():
        return True  # fleet instance: the machinery is right there in the tree
    m = _GH_URL_RE.search((url or "").lower())
    if not m:
        return True  # a github URL this cannot parse stays protected
    repos = _protected_set()
    if repos is None:
        return True  # explicit override, zero valid entries: stay closed
    return f"{m.group(1)}/{m.group(2)}" in repos

# Shell separators that start a new command. `|` is included so `foo | git push ...`
# is examined rather than swallowed as an argument of foo.
_SEPARATORS = {";", ";;", "&&", "||", "|", "|&", "&", "\n"}

# Wrappers that run another command. Stripping them is not cosmetic: `sudo gh pr
# merge --admin` was ALLOW because the gate asked whether token 0 was `gh`.
_WRAPPERS = {"sudo", "doas", "nohup", "command", "stdbuf", "nice", "ionice",
             "time", "timeout", "xargs", "setsid", "script", "caffeinate"}
# Shells that take a whole command as a single quoted argument.
_DASH_C_SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish"}


def _tokenize(command: str) -> tuple[list[str], bool]:
    """Tokens with shell OPERATORS as tokens in their own right.

    `shlex.split` does NOT separate `;`, so `true;gh pr merge --admin` came back
    as ['true;gh', 'pr', 'merge', '--admin'] and a gate keyed on token 0 never saw
    a gh command at all. One character defeated the whole thing (Codex round 4,
    filed minor, measured here as a full bypass on BOTH the merge and push sides).
    `punctuation_chars` is exactly the shlex mode for this and it is what the
    segment splitter always assumed it was being handed.

    Falls back on an unbalanced quote to a split that at least breaks on the
    operators, so a malformed command cannot launder a bypass through a broken
    tokenizer.
    """
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        return list(lex), True
    except ValueError:
        rough = command
        for op in (";", "&", "|"):
            rough = rough.replace(op, f" {op} ")
        return rough.split(), False


def _dash_c_payload(seg: list[str]) -> str | None:
    """The command string inside `bash -c '<command>'`, or None."""
    if not seg or Path(seg[0]).name not in _DASH_C_SHELLS:
        return None
    for i, tok in enumerate(seg[1:], start=1):
        # `-lc`, `-ic`, `-xc` are ONE flag cluster ending in c, and each carries a
        # command payload exactly like `-c`. Matching only the exact token `-c`
        # meant `bash -lc '<cmd>'` was never recognised as a shell payload, which
        # defeated BOTH the merge and push sides (Codex round 5).
        if (tok.startswith("-") and not tok.startswith("--")
                and tok.endswith("c") and i + 1 < len(seg)):
            return seg[i + 1]
    return None


# Commands that PRINT or READ their arguments and cannot execute them. `echo git
# push` and `ls git push` were both DENIED (Codex round 6, minor) because the
# token scan asks only whether the word appears. Being wrong about a name here
# costs a false DENY, never a bypass, so the list stays short and obvious --
# anything that can run a child (find -exec, sed -e, xargs, awk) is NOT on it.
_NON_EXECUTING = {
    "echo", "printf", "ls", "cat", "grep", "egrep", "fgrep", "rg", "man",
    "head", "tail", "wc", "which", "type", "basename", "dirname", "file",
    "stat", "less", "more", "sort", "uniq", "diff", "jq", "column", "tee",
}


def _tool_position(seg: list[str], tool: str) -> str:
    """THE ONE authority on whether this gate can see a tool's arguments.

    'absent' | 'plain' (tool is the command) | 'hidden' (tool is in there but
    something else is the command, so the real argv is not visible here).

    WHY ONE FUNCTION. Round 4 gave the MERGE side a token scan so a wrapper could
    not hide `gh`, and left the PUSH side keyed on token 0. Round 5 then found
    exactly that: `myrunner git push origin main` was ALLOW while the same shape
    with gh was DENY. The rule was right and it was implemented at one of the two
    places that needed it. A safety property maintained at N sites is waiting for
    the round that finds the N+1th, so both verdicts now ask this.
    """
    if not any(Path(t).name == tool for t in seg):
        return "absent"
    if Path(seg[0]).name == tool:
        return "plain"
    if Path(seg[0]).name in _NON_EXECUTING:
        # The word is an argument to something that prints or reads it. Not a
        # hidden invocation.
        return "absent"
    return "hidden"


def _logical_lines(command: str) -> list[str]:
    """Split on real newlines, honouring backslash continuations.

    A newline is WHITESPACE to shlex, never a separator token, so
    `true\ngit push origin main` tokenized as one segment beginning with `true`
    and the push check (which asked about token 0) never fired. Splitting before
    tokenizing is what makes each line its own command.
    """
    joined = re.sub(r"\\\n", " ", command)
    return [ln for ln in joined.split("\n") if ln.strip()]


def _strip_wrappers(seg: list[str]) -> tuple[list[str], str | None]:
    """Peel leading wrapper commands, returning the inner argv and the wrapper.

    The wrapper NAME is returned rather than discarded, because a wrapped merge is
    refused for being wrapped -- `sudo gh pr merge --auto` is not the plain form,
    and nobody sudos gh. Reporting which wrapper was seen makes the refusal
    explainable instead of mysterious.
    """
    found = None
    i = 0
    while i < len(seg):
        name = Path(seg[i]).name
        if name not in _WRAPPERS:
            break
        found = found or name
        i += 1
        # Consume the wrapper's own options and any bare numeric argument
        # (`timeout 5 gh ...`), so the inner command lands at position 0.
        while i < len(seg) and (seg[i].startswith("-") or seg[i].replace(".", "", 1).isdigit()):
            i += 1
    return seg[i:], found

# git flags taking a separate value, so the value is never mistaken for a positional
# (`git push --repo X origin main` must read origin as the remote, not X).
_GIT_VALUE_FLAGS = {"-o", "--push-option", "--repo", "--receive-pack", "--exec",
                    "--signed", "--force-with-lease", "-C", "--git-dir",
                    "--work-tree", "--namespace"}


def _split_segments(tokens: list[str]) -> list[list[str]]:
    """Split a token list into separate commands on shell separators."""
    segments: list[list[str]] = [[]]
    for tok in tokens:
        if tok in _SEPARATORS:
            segments.append([])
        else:
            segments[-1].append(tok)
    return [s for s in segments if s]


def _strip_env_prefix(seg: list[str]) -> list[str]:
    """Drop leading VAR=value assignments and `env`, so `FOO=1 git push` still reads."""
    i = 0
    while i < len(seg):
        tok = seg[i]
        if tok == "env":
            i += 1
        elif re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok):
            i += 1
        else:
            break
    return seg[i:]


def _resolve_dir(raw: str, base: str) -> str | None:
    """Resolve a directory argument, or None when it cannot be known.

    expandvars is what separates the two cases that matter. `cd $HOME/projects/x`
    is knowable and must stay gated. `cd $WORK/seed` inside a test script is a
    script-local variable this process never had, so it stays literal, and an
    unresolved `$` means the answer is None -> allow. Guessing there would deny a
    push to a throwaway local repo.
    """
    if not raw:
        return None
    expanded = os.path.expandvars(os.path.expanduser(raw))
    if "$" in expanded:
        return None
    p = Path(expanded)
    if not p.is_absolute():
        p = Path(base) / p
    try:
        resolved = p.resolve()
    except OSError:
        return None
    return str(resolved) if resolved.is_dir() else None


def _remote_url(repo_dir: str, remote: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", repo_dir, "remote", "get-url", remote],
                           capture_output=True, text=True, timeout=3)
    except Exception:
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _current_branch(repo_dir: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", repo_dir, "rev-parse", "--abbrev-ref", "HEAD"],
                           capture_output=True, text=True, timeout=3)
    except Exception:
        return None
    branch = r.stdout.strip()
    return branch if r.returncode == 0 and branch and branch != "HEAD" else None


def _is_github(url: str | None) -> bool:
    return bool(url) and "github.com" in url


# gh is Go/cobra, so a bool flag accepts BOTH `--admin` and `--admin=<value>`, and
# the value is read by strconv.ParseBool. Measured against the real binary before
# fixing (Codex major, PR #155):
#
#   $ gh pr merge --admin=notabool 999999
#   invalid argument "notabool" for "--admin" flag: strconv.ParseBool: ...
#   $ gh pr merge --admin=true 999999 --squash
#   GraphQL: Could not resolve to a PullRequest with the number of 999999.
#
# The first proves the `=` spelling is accepted; the second proves `--admin=true`
# clears flag parsing and reaches the merge. Matching the bare token `--admin` let
# every truthy spelling through the gate whose whole job is to refuse them.
#
# ParseBool's exact vocabulary, not a lowercase-and-compare: `T` and `t` are true
# while `TrUe` is an ERROR to gh, so treating any case-fold of "true" as truthy
# would be a different set than the one the tool implements.
#
# ROUND 3 CHANGED THE RULE, NOT THE PATTERN LIST. Two reviews found two evasions
# of the denylist above, and the probe written to confirm the second found a third
# that was never reported:
#
#   gh pr merge --admin                        DENY    round 1 shipped this
#   gh pr merge --admin=true                   ALLOW   round 2, the = spelling
#   gh -R owner/repo pr merge --admin          ALLOW   round 3, reported
#   gh --repo owner/repo pr merge --admin      ALLOW   round 3, same class
#   gh --hostname github.com pr merge --admin  ALLOW   found by the probe
#
# The last three are not more flags to add. ANY gh global flag taking a SEPARATE
# value pushes that value into the positional stream and shifts the subcommand out
# from under a positional check. That is gh's grammar: this repo neither owns it
# nor can enumerate it. Three spellings in three rounds is the signal to stop
# patching and invert the rule.
#
# A DENYLIST fails OPEN on the shape you did not think of. An ALLOWLIST fails
# CLOSED. Anything that is not exactly the safe invocation is refused, so a
# grammar feature nobody here has heard of is denied by construction rather than
# by having been anticipated. Same principle as the capability token: authority
# granted narrowly and explicitly, never inferred from the absence of a known-bad
# marker.
#
# THE SAFE SHAPE:  gh pr merge --auto [method] [pr-ref]
# No global flags, no env prefix. `--auto` is REQUIRED because it is the only
# merge that defers to the required checks -- GitHub holds the PR until they pass.
# It is also exactly what linear-worker.sh and converge.sh already run, so
# requiring it breaks no measured caller.
#
# HONEST COST: a gh command carrying a bare `merge` token that is not this shape
# is refused and must be rephrased. That is a real false positive. It is the right
# direction for the most irreversible action in the fleet, and the deny message
# names the shape to use.
_GH_MERGE_ALLOWED_FLAGS = {
    "--auto",                       # required: the deferral to required checks
    "--squash", "-s", "--merge", "-m", "--rebase", "-r",
    "--delete-branch", "-d",
}
# Used ONLY to keep non-merge pr commands out of the trigger. Listing one wrong or
# missing one costs a false DENY, never a false ALLOW.
_GH_PR_OTHER_SUBCOMMANDS = {
    "create", "list", "view", "checkout", "close", "comment", "diff", "edit",
    "ready", "reopen", "status", "lock", "unlock", "review", "update-branch",
}
_PR_REF = re.compile(r"^(?:\d+|https://github\.com/[^/]+/[^/]+/pull/\d+)$")

_SAFE_SHAPE = ("the merges this gate permits are:\n"
               "    gh pr merge --auto [--squash] [<n>]\n"
               "    gh pr merge --squash <n>   only when GitHub reports every "
               "required check success on the PR head (ASK-5997)\n"
               "  no global flags (-R / --repo / --hostname), no env prefix, "
               "no other flags.")


def _merge_verdict(seg: list[str], cwd: str, note: str | None = None) -> str | None:
    """An unsafe `gh ... merge` invocation -> reason. Anything else -> None.

    The trigger is deliberately broad -- a `gh` token ANYWHERE plus a `merge`
    token -- because over-triggering costs a rephrase while under-triggering costs
    an unchecked merge into main. Keying it on token 0 was the round-4 hole: any
    wrapper or an unsplit `;` moved gh off position 0 and the trigger went quiet.
    Scanning for the token and THEN demanding position 0 keeps the fail-closed
    direction: being unable to see the shape is a refusal, not a pass.
    """
    if not seg:
        return None
    where = _tool_position(seg, "gh")
    if where == "absent" or "merge" not in seg:
        return None
    if where == "hidden":
        return ("a `gh ... merge` appears here but not as the command itself, so "
                "this gate cannot see its real arguments.\n  " + _SAFE_SHAPE)
    args = seg[1:]
    # `gh pr list --search merge` and friends: a different pr subcommand in the
    # subcommand slot means this was never a merge. Recognised only in the
    # no-global-flag form; with a global flag present it falls through to the
    # shape check and is refused, which is the safe direction.
    if len(args) >= 2 and args[0] == "pr" and args[1] in _GH_PR_OTHER_SUBCOMMANDS:
        return None

    if note:
        return (f"{note} on a gh merge can change what it does without changing a "
                "single argument (GH_REPO / GH_HOST retarget it; a wrapper hides "
                f"it).\n  " + _SAFE_SHAPE)
    if args[:2] != ["pr", "merge"]:
        return ("this is not the plain `gh pr merge` form. A global flag that "
                "takes a value (-R, --repo, --hostname) shifts the subcommand, "
                "which is how two earlier bypasses worked, so every form but the "
                "plain one is refused.\n  " + _SAFE_SHAPE)

    rest, pin = _split_head_pin(args[2:])
    unknown = [t for t in rest
               if t not in _GH_MERGE_ALLOWED_FLAGS and not _PR_REF.match(t)]
    if unknown:
        return (f"unrecognised argument(s) on a merge: {unknown}. Refusing rather "
                "than guessing what they do -- `--admin` in every spelling lands "
                "here.\n  " + _SAFE_SHAPE)
    if "--auto" not in rest:
        # A merge without --auto is allowed ONLY against a local green receipt.
        #
        # WHY THIS CHANGED (2026-08-25). The text here used to assert that
        # --auto "lets GitHub hold the PR until 'validate' and
        # 'kipi/reviewer-approved' pass". On a repo with no branch protection
        # that sentence is false in both halves: neither context is ever posted,
        # and GitHub REFUSES --auto outright with
        #   "Protected branch rules not configured for this branch"
        # Measured on ASK_AI_consultant: 3 of 6 merge attempts errored that way,
        # and two RED PRs would have merged instantly against an empty
        # statusCheckRollup because nothing was holding them.
        #
        # Requiring protection instead would be strictly worse. A required
        # context that nothing posts blocks every PR forever, which would wedge
        # the only route work has off a contaminated checkout.
        #
        # So the deferral target moves from a check that may not exist to proof
        # that someone actually ran the tests. This LOOSENS nothing: --auto is
        # still accepted unchanged wherever real checks exist, and --admin is
        # still refused above.
        # `cwd` is a PARAMETER, not a global (Codex major, PR #269 round 2).
        # The receipt deferral was added reading a `cwd` that _merge_verdict
        # never took, so every non---auto merge raised NameError and the hook
        # exited 1. Exit 1 is not a block: PreToolUse treats a crashed hook as
        # no opinion, so the one shape this gate exists to refuse was the one
        # shape that walked straight through. A gate that fails open on its
        # own error is worse than no gate, because it is trusted.
        # GitHub's own answer comes first, and only it can open this path
        # (ASK-5997). See _github_reports_required_green for why this is not a
        # bypass.
        #
        # The order is read BESIDE it (ASK-4947). One after the other, 3 of 10 plain merges of a
        # green PR ran out of time on 2026-12-24, with GitHub at its usual 0.5 s a call.
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as beside:
            order = beside.submit(_open_order, rest, cwd)
            if _github_reports_required_green(rest, cwd, pin):
                return order.result()
            reason = _receipt_missing(rest, cwd)
            return reason + "\n  " + _SAFE_SHAPE if reason else order.result()
    return _open_order(rest, cwd)


_SHA40 = re.compile(r"^[0-9a-f]{40}$")


# Said beside an allow, in main(). One line when the order gate could not answer.
_notes: list[str] = []
# False when the payload says that its sender asks spec-merge-gate.py itself. main() sets it.
_ask_order: list[bool] = [True]


def _open_order(rest: list[str], cwd: str) -> str | None:
    """Why spec-merge-gate.py refuses this PR's work order, or None.

    WHY (ASK-4947). The worker and the redrives ask that gate before they merge. A session's plain
    `gh pr merge --auto --squash <n>` never did, and on 2026-12-23 six PRs merged that way with an
    order still in-progress, so nothing knew that their run step was owed.

    It refuses on the gate's own 2 with a reason, and when the time is up (_not_checked). A gate that
    is missing, crashes or cannot tell (3) allows, because branch protection still holds the PR and a
    fault here would stop every merge. It says so in one line.

    LOADED, NOT STARTED. A second python took a start and an end out of the same five seconds, and
    its GitHub calls outlived it when it was killed (PR #1688, second reader).

    pr-owner.py sends its merges through this hook too, asks the order gate next, and reads any
    word on an allow as no allow (PR #1688 round 1). So its payload says so and nothing is asked here.
    """
    if not _ask_order[0]:
        return None
    ref = next((t for t in rest if _PR_REF.match(t)), "")
    if not ref:   # gh takes the PR of the current branch, so this asks for the same one
        mine = _gh_json(["pr", "view", "--json", "number"], cwd, _gh_deadline[0])
        ref = str(mine.get("number") or "") if isinstance(mine, dict) else ""
    if not ref:
        return _not_checked("this branch's PR", "GitHub did not say which PR that is")
    if ref.startswith("https://"):
        ours = re.search(r"github\.com[:/]+(.+?)(?:\.git)?/?$", _remote_url(cwd, "origin") or "")
        if not ours or f"github.com/{ours.group(1)}/pull/".lower() not in ref.lower():
            return None  # another repo's PR: this checkout holds no order for it
    try:
        spec = importlib.util.spec_from_file_location(
            "spec_merge_gate", Path(__file__).resolve().parent / "spec-merge-gate.py")
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        rc, said = gate.check(ref.rsplit("/", 1)[-1], _repo_root(cwd), own_order=True, until=_gh_deadline[0])
        if rc == 0:
            return None
        if rc == 2 and said:
            return _OwnStep(said)
        why = (said or f"exit {rc}").splitlines()[-1]
    except (Exception, SystemExit) as exc:  # noqa: BLE001
        why = type(exc).__name__
    return _not_checked(ref, why)


class _OwnStep(str):
    """A refusal that names its own next step, so REMEDY does not follow it.

    REMEDY tells the reader which merge command to give. After a refusal of exactly that command it
    sent an unattended agent round in a circle (PR #1688, second reader).
    """


_TIME_IS_UP = ("the time for this check is up and it has no answer, so it refuses. The other way is no better: "
               "a hook that the runner ends says nothing, and the command goes through unasked. Nothing is "
               "known to be wrong. Wait a minute, then send the same command again.")


def _not_checked(what: str, why: str) -> str | None:
    if time.monotonic() >= _gh_deadline[0] - 0.05:
        return _OwnStep(f"the work order of {what} was not read: {_TIME_IS_UP}")
    _notes.append(f"merge-bypass-gate: the work order of {what} was not checked, and the merge goes on "
                  f"({why[:160]})")
    return None


def _split_head_pin(rest: list[str]) -> tuple[list[str], str | None]:
    """Pull `--match-head-commit <sha>` out of the merge args.

    It is the one flag that makes a plain merge race-free: GitHub refuses the
    merge if the head moved after this gate read it (PR #974 r2). Only a full
    40-hex value is lifted out; any other spelling stays in `rest` and is
    refused as an unrecognised argument, the fail-closed direction.
    """
    out: list[str] = []
    pin: str | None = None
    i = 0
    while i < len(rest):
        tok = rest[i]
        val = None
        if tok == "--match-head-commit" and i + 1 < len(rest):
            val, step = rest[i + 1], 2
        elif tok.startswith("--match-head-commit="):
            val, step = tok.split("=", 1)[1], 1
        if val is not None and _SHA40.match(val) and pin in (None, val):
            pin = val
            i += step
            continue
        out.append(tok)
        i += 1
    return out, pin


# ONE wall-clock budget for EVERY gh network call a single classify() makes.
# The hook runs under a 5s PreToolUse timeout (settings-template.json). Round 1
# of PR #974 measured the first version, which budgeted only the green lookup
# (3s) and then ran _protection_exists at timeout=20: at ~1.9s per gh call the
# hook was KILLED, emitted no deny, and a `&& git push origin main` in the same
# command walked through with it. Per-call budgets do not add up; one deadline
# does. Spent budget -> the gh call fails -> unknown -> deny.
# The local `git` calls on the push side are NOT on this budget: an exhausted
# _remote_url returns None, which reads as "not GitHub" -> allow.
# The green lookup is TWO round-trips, not five: `pr view`, then protection,
# status, check-runs and the status list in PARALLEL (PR #974 r2 measured the
# serial version flipping to deny at ~0.55s/call, inside the 0.4-0.6s range seen live).
#
# COUNTED FROM THE PROCESS'S FIRST LINE, WITH ROOM FOR THE START (ASK-4947). It was 4.0 from the
# start of the decision. With a slow GitHub the whole hook then took 4.3 to 4.7 s at load 75 and
# 6.5 s once, past the 5 s at which the runner ends it. On 2026-12-24 at load 85 to 105 the slowest
# of 310 python starts took 0.61 s to its first line, and a real refusal took 2.7 s at most. A test
# reads the runner's limit from the settings and holds these two numbers under it.
_ANSWER_TIMEOUT_S = 3.5  # _answer_in_time() refuses here, whatever still hangs
_GH_BUDGET_S = 3.2       # the last call to GitHub ends here, so a refusal can still say what it waited for
_GREEN_LOOKUP_BUDGET_S = 3.0
_gh_deadline = [0.0]
# The process's first line, when this file runs as the hook. None when a test imports it: the clock
# would be old by then, and the end in _answer_in_time() would take the test process with it.
_hook_began: list[float | None] = [None]
# What the green lookup already learned, so the receipt path after it does not
# pay for the same answers again (PR #974 r2: it starved on the shared budget).
# Reset per classify(). Keys: ("head", cwd, pr) -> sha;
# ("unprotected", cwd, branch) -> True only on GitHub's "Branch not protected".
_lookup_cache: dict[tuple, object] = {}


def _gh_timeout(cap: float) -> float:
    """Seconds left for one gh call, capped. Raises when spent, so each caller's
    existing except-branch turns it into its own fail-closed answer."""
    left = _gh_deadline[0] - time.monotonic()
    if left <= 0.05:
        raise TimeoutError("gh budget spent")
    return min(cap, left)


def _gh_parallel(calls: list[list[str]], cwd: str, deadline: float) -> list:
    """Run gh calls concurrently. Each result is (rc, stdout, stderr) or None on
    any failure or a spent budget. Every child is killed on the way out."""
    procs: list = []
    results: list = [None] * len(calls)
    try:
        for args in calls:
            procs.append(subprocess.Popen(["gh", *args], cwd=cwd, text=True,
                                          stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE))
        for i, pr in enumerate(procs):
            try:
                left = min(_gh_timeout(_GH_BUDGET_S), deadline - time.monotonic())
                if left <= 0.05:
                    break
                out, err = pr.communicate(timeout=left)
                results[i] = (pr.returncode, out, err)
            except Exception:  # noqa: BLE001
                break
    except Exception:  # noqa: BLE001
        pass
    finally:
        for pr in procs:
            if pr.poll() is None:
                pr.kill()
                try:
                    pr.communicate(timeout=1)
                except Exception:  # noqa: BLE001
                    pass
    return results


def _gh_json(args: list[str], cwd: str, deadline: float):
    """One `gh` call parsed as JSON, or None on ANY failure or a spent budget."""
    return _parse_json(_gh_parallel([args], cwd, deadline)[0])


def _parse_json(res):
    if not res or res[0] != 0:
        return None
    try:
        return json.loads(res[1])
    except Exception:  # noqa: BLE001
        return None


def _the_judge_wrote(status: dict, head: str, base: str, cwd: str, deadline: float) -> bool:
    """A branch's own workflow posts as the same app and the same creator (sp-14f2ae1c), so road-repair.py's fake()
    asks GitHub for the run the status names. No answer in time is no: the caller refuses.
    The run and its jobs are asked together: one by one they spent the budget of a real green (PR #1888 r1)."""
    url, why = str(status.get("target_url") or ""), "GitHub gave no answer about its run in time"
    run = "actions/runs/" + url.rsplit("/", 1)[-1]
    paths = [run, run + "/jobs?per_page=100"] if run[13:].isdigit() else []

    def ask(path):
        said = ready[path] if path in ready else _gh_json(["api", "repos/{owner}/{repo}/" + path], cwd, deadline)
        if said is None:
            raise RuntimeError(why)
        return said
    try:
        spec = importlib.util.spec_from_file_location(
            "road_repair", Path(__file__).resolve().parent / "road-repair.py")
        repair = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(repair)
        ready = dict(zip(paths, map(_parse_json, _gh_parallel(
            [["api", "repos/{owner}/{repo}/" + p] for p in paths], cwd, deadline))))
        said = repair.fake(url, status.get("created_at"), head, base, ask)
        if said == "":
            return True
        why = said or "its run still goes on"
    except (Exception, SystemExit):  # noqa: BLE001
        pass
    _lookup_cache[("road", cwd)] = why
    return False


def _github_reports_required_green(rest: list[str], cwd: str,
                                   pin: str | None = None) -> bool:
    """True ONLY when GitHub says every required check is success on the PR head.

    WHY A PLAIN MERGE IS ALLOWED HERE (ASK-5997, sp-4166f24d). Consulting PR #701,
    2026-11-30: validate and kipi/reviewer-approved both green, mergeStateStatus
    CLEAN. `gh pr merge --auto` was refused BY GITHUB ("Pull request is in clean
    status": auto-merge cannot be armed on a PR that is already mergeable), and
    the plain merge was refused by this gate. A PR that went green before it was
    armed could never merge, by any sanctioned path.

    This is not a bypass. GitHub enforces the same required checks on a plain
    merge as on an auto-merge; `--admin` is what skips them, and `--admin` is
    still refused before this function is reached (unknown-flag rule). The plain
    merge only covers the case where auto-merge cannot be armed.

    What it trusts, and what it never trusts:
      - the required list comes from branch protection on the PR's base branch,
        never a hardcoded list, so a newly required check is honoured unread;
      - the results come from the combined-status, status-list and check-run APIs for the
        PR's CURRENT headRefOid, so a green on an older sha counts for nothing;
      - never a local file. The receipt path below is the same actor's word.
    Any failed protection, combined-status or check-run call, spent budget, missing check,
    pagination gap, or untrusted evidence for a pinned check -> False; the caller refuses.

    Residual: an actor holding the admin credential can POST a success status
    for a context with no app pin. That is equally true for `--auto`, so this
    opens nothing new; the server-side fix is a pinned app_id on the check.
    """
    prs = [t for t in rest if t.isdigit()]
    # URL refs can name another repo than `cwd`; only a bare number is looked up
    # in the same repo the merge will act on.
    if len(prs) != 1 or len(prs) != len([t for t in rest if _PR_REF.match(t)]):
        return False
    # Squash only. Every fleet caller squashes; a merge commit or a rebase onto
    # main is a different action this path was never asked to open (PR #974 r1).
    flags = set(rest)
    if not flags & {"--squash", "-s"} or flags & {"--merge", "-m", "--rebase", "-r"}:
        return False
    pr = prs[0]
    deadline = time.monotonic() + _GREEN_LOOKUP_BUDGET_S

    view = _gh_json(["pr", "view", pr, "--json", "state,headRefOid,baseRefName"],
                    cwd, deadline)
    if not isinstance(view, dict) or view.get("state") != "OPEN":
        return False
    head, base = view.get("headRefOid"), view.get("baseRefName")
    if not (isinstance(head, str) and _SHA40.match(head)
            and isinstance(base, str) and base):
        return False
    _lookup_cache[("head", cwd, pr)] = head
    if pin is not None and pin != head:
        return False  # the caller pinned a head that is no longer the head

    req_res, status_res, runs_res, list_res = _gh_parallel([
        ["api", f"repos/{{owner}}/{{repo}}/branches/{base}/protection"
                "/required_status_checks"],
        ["api", f"repos/{{owner}}/{{repo}}/commits/{head}/status?per_page=100"],
        ["api", f"repos/{{owner}}/{{repo}}/commits/{head}/check-runs?per_page=100"],
        ["api", f"repos/{{owner}}/{{repo}}/commits/{head}/statuses?per_page=100"],  # last: only a pinned status needs it
    ], cwd, deadline)
    if (req_res and req_res[0] != 0
            and "Branch not protected" in (req_res[2] or "") + (req_res[1] or "")):
        _lookup_cache[("unprotected", cwd, base)] = True
    req = _parse_json(req_res)
    if not isinstance(req, dict):
        return False
    required: dict[str, object] = {}
    for c in req.get("checks") or []:
        if isinstance(c, dict) and isinstance(c.get("context"), str):
            required[c["context"]] = c.get("app_id")
    for ctx in req.get("contexts") or []:
        if isinstance(ctx, str):
            required.setdefault(ctx, None)
    if not required:
        return False  # nothing required: nothing GitHub would hold, no opinion

    status, runs = _parse_json(status_res), _parse_json(runs_res)
    if not isinstance(status, dict) or not isinstance(runs, dict):
        return False
    if status.get("sha") not in (None, head):
        return False
    statuses = status.get("statuses") or []
    check_runs = runs.get("check_runs") or []
    if (status.get("total_count", len(statuses)) > len(statuses)
            or runs.get("total_count", len(check_runs)) > len(check_runs)):
        return False  # a page this did not read could hold a failing run

    status_ok = {s.get("context") for s in statuses
                 if isinstance(s, dict) and s.get("state") == "success"}
    latest: dict[tuple[str, object], dict] = {}
    for cr in check_runs:
        if not isinstance(cr, dict) or cr.get("head_sha") not in (None, head):
            continue
        key = (cr.get("name"), (cr.get("app") or {}).get("id"))
        if key not in latest or (cr.get("id") or 0) > (latest[key].get("id") or 0):
            latest[key] = cr

    def run_ok(name: str, app_id) -> bool:
        hits = [cr for (n, a), cr in latest.items()
                if n == name and (app_id is None or a == app_id)]
        return bool(hits) and all(cr.get("status") == "completed"
                                  and cr.get("conclusion") == "success"
                                  for cr in hits)

    status_seen = {s.get("context") for s in statuses if isinstance(s, dict)}
    listed = _parse_json(list_res)
    listed = [s for s in listed if isinstance(s, dict)] if isinstance(listed, list) else []
    for ctx, app_id in required.items():
        if app_id is not None:
            # A run names its app; a status names only its creator, and only in the list. kipi/road is a status
            # because GitHub does not count its check run (ASK-3829, step C4), and `gh` with the Mac's login can
            # post one of that name on top of the real one. So only the newest counts, and only from GitHub Actions.
            has_run = any(n == ctx and a == app_id for n, a in latest)
            named = [s for s in listed if s.get("context") == ctx]
            has_status = ctx in status_seen or bool(named)
            if not (has_run or has_status) or (has_run and not run_ok(ctx, app_id)):
                return False
            if ctx == "kipi/road" and not has_status:
                return False  # the judge writes a status; a job that is only called so makes a green run (PR #1885)
            if has_status:
                if not named or app_id != 15368:
                    return False
                newest = max(named, key=lambda s: s.get("id") or 0)
                creator = newest.get("creator")
                if (newest.get("state") != "success" or not isinstance(creator, dict)
                        or creator.get("login") != "github-actions[bot]"):
                    return False
                if ctx == "kipi/road" and not _the_judge_wrote(newest, head, base, cwd, deadline):
                    return False
            continue
        # Unpinned: EVERY piece of evidence must agree, never any one of them.
        # An `or` let a success status hide a failed same-name run (PR #974 r1).
        has_run = any(n == ctx for (n, _a) in latest)
        if not (ctx in status_seen or has_run):
            return False
        if ctx in status_seen and ctx not in status_ok:
            return False
        if has_run and not run_ok(ctx, None):
            return False
    return True


def _protection_exists(cwd: str) -> bool | None:
    """True when the repo's default branch has required status checks.

    None means the question could not be answered, and every caller treats that
    as "assume it does", because the receipt path must never open on a repo whose
    protection state is unknown.
    """
    if _lookup_cache.get(("unprotected", cwd, "main")):
        return False  # GitHub's own sentence, read moments ago (ASK-5997)
    try:
        r = subprocess.run(
            ["gh", "api", "repos/{owner}/{repo}/branches/{branch}/protection"
             .replace("{branch}", "main"),
             "-q", ".required_status_checks.contexts | length"],
            cwd=cwd, capture_output=True, text=True, timeout=_gh_timeout(20))
    except Exception:
        return None
    if r.returncode != 0:
        # ONLY GitHub's own sentence counts as "not protected". A BARE 404 is
        # ambiguous -- it is also what a missing repo, a revoked token and a
        # typo'd remote return -- and reading it as "unprotected" would open the
        # local-receipt path on exactly the failures where you least want it
        # open. Measured against the fixture repos in this suite: their origin
        # points at a repo that does not exist, and a bare-404 rule classified
        # them as unprotected, which is the wrong answer arrived at by accident.
        blob = (r.stderr or "") + (r.stdout or "")
        if "Branch not protected" in blob:
            return False
        return None
    try:
        return int(r.stdout.strip()) > 0
    except ValueError:
        return None


def _receipt_missing(rest: list[str], cwd: str) -> str | None:
    """None when a trustworthy green receipt covers this PR's CURRENT head.

    A receipt is only worth the sha it names. One written before the branch
    moved must not clear a merge, so the head is re-read and compared. If it
    cannot be read at all this fails CLOSED, because "could not check" and
    "checked and fine" are the two answers a gate must never merge.
    """
    # A LOCAL FILE MAY NOT OUTRANK A REQUIRED CHECK (Codex major, PR #269 r6).
    #
    # The receipt is written by pr_verify.py, in this working tree, by the same
    # actor this gate constrains. Nothing stops that actor writing
    # {"result": "green", "sha": <the real head>} by hand instead of running the
    # floor. It cannot be made unforgeable against a local agent, and pretending
    # otherwise is worse than admitting it: the receipt defends against
    # FORGETTING to verify, never against a deliberate bypass.
    #
    # So it is only ever offered where there is nothing better. The deferral
    # exists for repos with NO branch protection, where `--auto` is refused by
    # GitHub outright and the required contexts are never posted -- there, a
    # receipt beats nothing. Where protection DOES exist, GitHub is holding the
    # real line and no local file may step in front of it.
    #
    # Unknown counts as protected. "Could not check" and "checked and fine" are
    # the two answers a gate must never merge.
    protected = _protection_exists(cwd)
    if protected is not False:
        why = ("this branch is protected, so GitHub is already holding the "
               "required checks" if protected
               else "the protection state could not be read, so this assumes it "
                    "is protected")
        if ("road", cwd) in _lookup_cache:
            why = "the green kipi/road was not accepted: %s" % _lookup_cache[("road", cwd)]
        return ("a merge without --auto is refused here: %s. A green receipt is "
                "a LOCAL file written by the same actor this gate constrains, "
                "so it may not outrank a required check.\n"
                "  Let the machinery merge it:  gh pr merge --auto --squash <n>"
                % why)

    prs = [t for t in rest if t.isdigit()]
    if len(prs) != 1:
        # `<n>` really IS optional in the safe shape, and the help is right to
        # say so: `gh pr merge --auto` infers the PR from the current branch and
        # GitHub does the holding either way. It is only optional THERE (Codex
        # minor, PR #269 round 7). This path has to name a file on disk, so it
        # needs the number, and the message now says which of the two it is
        # talking about instead of appearing to contradict the shape above it.
        return ("a merge WITHOUT --auto needs exactly one PR number, so the "
                "green receipt can be looked up on disk. (`<n>` is optional in "
                "the safe shape below because `--auto` infers it from the "
                "current branch; this path cannot.)")
    pr = prs[0]
    # The receipt lives at the REPO ROOT, and `cwd` is wherever the shell
    # happens to be (Codex major, PR #269 round 4). Joining `.prd-os` onto a
    # subdirectory finds nothing, so a perfectly good green receipt read as
    # absent and the gate refused an unattended merge it should have allowed.
    # It fails CLOSED, so this was a false BLOCK and not a hole -- and a gate
    # that blocks correct work is how a gate gets switched off, which is the
    # slower version of the same failure.
    #
    # `--show-toplevel` from `cwd`, and only that: if `cwd` is not inside a
    # repository there is nothing to resolve and the old behaviour stands,
    # which still fails closed.
    root = cwd
    try:
        top = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=10)
        if top.returncode == 0 and top.stdout.strip():
            root = top.stdout.strip()
    except Exception:
        pass
    path = os.path.join(root, ".prd-os", "pr-receipts", f"pr-{pr}.json")
    try:
        with open(path) as fh:
            receipt = json.load(fh)
    except Exception:
        # THE PATH HAS TO NAME A FILE THAT EXISTS (Codex major, PR #269 r5).
        # This said `automation/pr_verify.py`, which was in no repo in the fleet,
        # and nothing wrote .prd-os/pr-receipts/ either -- so this branch could
        # never be satisfied and every non---auto merge was refused forever. The
        # gate was not looser than it looked, it was INERT in the one direction
        # it had just been widened. The producer now exists at the path below and
        # is the only writer of that directory.
        return (f"no green receipt for PR #{pr}. Run:\n"
                f"      python3 q-system/.q-system/scripts/pr_verify.py {pr}\n"
                "  which runs verify.sh --full against the PR head and treats a "
                "zero-test run as a FAILURE, the case that let two red PRs look "
                "mergeable.")
    if receipt.get("result") != "green":
        return f"the receipt for PR #{pr} does not say green."
    try:
        cached = _lookup_cache.get(("head", cwd, pr))
        head = cached and subprocess.CompletedProcess([], 0, cached, "")
        head = head or subprocess.run(
            ["gh", "pr", "view", pr, "--json", "headRefOid", "-q", ".headRefOid"],
            cwd=cwd, capture_output=True, text=True, timeout=_gh_timeout(20))
        current = head.stdout.strip() if head.returncode == 0 else ""
    except Exception:
        current = ""
    if not current:
        return (f"could not read PR #{pr}'s current head, so its receipt cannot "
                "be trusted. Refusing rather than assuming.")
    if receipt.get("sha") != current:
        return (f"the receipt for PR #{pr} covers {str(receipt.get('sha'))[:12]} "
                f"but the head is now {current[:12]}. Re-verify.")
    return None


def _work_tree_of(path: str) -> str:
    """The work tree for a `.git` dir, else the path itself.

    A `.git` dir is not a work tree: `rev-parse --show-toplevel` fails in it, so
    the fleet-marker check in _protected_repo read <repo>/.git/q-system and fell
    through to the remote set. That turned the deny OFF on every instance, for
    `--git-dir` (PR #1112 review r1, major) and for `-C <repo>/.git` (r2, minor).
    A bare repo has no work tree, and the remote set still applies to it.
    Cut at the `.git` component, not only a path ending in it: a cwd or -C of
    `<repo>/.git/hooks` had the same hole (sp-81f9f3a1).
    """
    parts = Path(path).parts
    if ".git" in parts:
        cut = len(parts) - 1 - parts[::-1].index(".git")
        return str(Path(*parts[:cut])) if cut else path
    return path


def _push_verdict(seg: list[str], cwd: str) -> str | None:
    """`git push` landing on a protected branch of a GitHub remote -> reason."""
    if not seg:
        return None
    # Same authority the merge side uses. Round 5 found this side still keyed on
    # token 0, so a wrapper hid the push while the identical shape with gh was
    # already refused. One rule, asked in both places.
    where = _tool_position(seg, "git")
    if where == "absent" or "push" not in seg:
        return None
    if where == "hidden":
        return ("a `git ... push` appears here but not as the command itself, so "
                "this gate cannot see which branch it targets.\n  "
                "Run the push as the command itself, without a wrapper.")

    # The session cwd can itself be inside a .git dir (sp-81f9f3a1, PR #1112 r3).
    repo_dir = _work_tree_of(cwd)
    args: list[str] = []
    i = 1
    saw_push = False
    while i < len(seg):
        tok = seg[i]
        if tok == "-C" and i + 1 < len(seg):
            # `git -C <dir> push ...` targets ANOTHER repo. Resolving origin in the
            # session cwd instead would deny a push to a temp repo while missing a
            # push to the real one.
            resolved = _resolve_dir(seg[i + 1], cwd)
            if resolved is None:
                return None
            repo_dir = _work_tree_of(resolved)
            i += 2
            continue
        if not saw_push and (tok == "--git-dir" or tok.startswith("--git-dir=")):
            # ASK-6952: `git --git-dir=<p> push` targets <p>'s repo, same as -C.
            # Reading origin in the session cwd instead missed the protected
            # remote whenever the push was run from outside the repository.
            # git -C into a .git dir answers remote get-url and rev-parse.
            if tok == "--git-dir":
                if i + 1 >= len(seg):
                    return None
                raw, step = seg[i + 1], 2
            else:
                raw, step = tok.split("=", 1)[1], 1
            resolved = _resolve_dir(raw, cwd)
            if resolved is None:
                return None
            repo_dir = _work_tree_of(resolved)
            i += step
            continue
        if not saw_push:
            if tok == "push":
                saw_push = True
            i += 1
            continue
        args.append(tok)
        i += 1

    if not saw_push:
        return None

    # Positionals only: <remote> [<refspec>...]
    positionals: list[str] = []
    j = 0
    while j < len(args):
        tok = args[j]
        if tok in _GIT_VALUE_FLAGS:
            j += 2
            continue
        if tok.startswith("-"):
            j += 1
            continue
        positionals.append(tok)
        j += 1

    remote = positionals[0] if positionals else "origin"
    refspecs = positionals[1:]

    # A URL typed straight on the command line never reaches `remote get-url`.
    url = remote if re.match(r"^(https?://|git@|ssh://)", remote) else _remote_url(repo_dir, remote)
    if not _is_github(url):
        return None
    if not _protected_repo(url, repo_dir):
        # No fleet marker in the tree and not in the protected remote set:
        # there are no 'validate' / 'kipi/reviewer-approved' checks to skip,
        # so the deny's remedy does not exist there (sp-9154c64d).
        return None

    if refspecs:
        # `src:dst` lands on dst; a bare name lands on itself.
        targets = [rs.split(":")[-1] for rs in refspecs]
    else:
        branch = _current_branch(repo_dir)
        if branch is None:
            return None
        targets = [branch]

    hit = [t for t in targets if t.lstrip("+").split("/")[-1] in PROTECTED_BRANCHES]
    if not hit:
        return None
    return (f"pushing straight to {hit[0]!r} on a GitHub remote skips the pull "
            "request, and both required checks live on the PR.")


def classify(command: str, cwd: str, _depth: int = 0) -> tuple[str, str]:
    """THE decision. One constructor, so the property has one place to be wrong.

    Lesson `a-safety-property-enforced-at-n-sites-is-not-a-chokepoint`: a rule
    maintained by N cooperating checks is waiting for the round that finds the
    N+1th seam. The hook body below only renders what this returns.
    """
    if not command or not command.strip():
        return "allow", ""
    if _depth == 0:
        _gh_deadline[0] = (_hook_began[0] or time.monotonic()) + _GH_BUDGET_S
        _lookup_cache.clear()
        _notes.clear()
    if _depth > 4:
        # A wrapper chain deep enough to hit this is not a command anyone types.
        return "deny", ("nested shell wrappers too deep to analyse.\n  " + _SAFE_SHAPE)

    # Newlines first: shlex treats a newline as WHITESPACE, never a separator, so
    # a two-line command arrived as ONE segment whose first token was line 1's
    # command and neither verdict ever saw line 2 (Codex round 5).
    parsed = True
    segments: list[list[str]] = []
    for line in _logical_lines(command):
        toks, ok = _tokenize(line)
        parsed = parsed and ok
        segments.extend(_split_segments(toks))

    cur_dir = cwd
    for raw_seg in segments:
        seg = _strip_env_prefix(raw_seg)
        if not seg:
            continue
        # An env prefix is not cosmetic on a merge: GH_REPO / GH_HOST retarget gh
        # without changing one argument, so the same argv can merge in a different
        # repo. The prefix was previously stripped and forgotten.
        note = "an environment prefix" if len(seg) != len(raw_seg) else None

        # ORDER IS LOAD-BEARING: strip wrappers BEFORE looking for a `-c` payload.
        # The first version checked the payload first, so `sudo bash -c '<cmd>'`
        # found no shell at position 0 (it found `sudo`), stripped the wrapper, and
        # never looked again -- ALLOW. Caught by this file's own reproducer, not by
        # the probe that only tried each evasion on its own. Evasions compose.
        seg, wrapper = _strip_wrappers(seg)
        if not seg:
            continue
        if wrapper:
            note = f"a `{wrapper}` wrapper"

        # `bash -c '<command>'` hides an entire command inside one quoted token.
        # Recurse on the payload instead of pretending the outer word is the whole
        # story. Found by Codex round 4, filed minor, measured as a full bypass:
        # `bash -c 'gh pr merge 155 --admin'` was ALLOW.
        payload = _dash_c_payload(seg)
        if payload is not None:
            decision, reason = classify(payload, cur_dir, _depth + 1)
            if decision == "deny":
                return "deny", reason
            continue

        if Path(seg[0]).name == "cd" and len(seg) > 1:
            resolved = _resolve_dir(seg[1], cur_dir)
            cur_dir = resolved if resolved else cur_dir
            continue
        # `cur_dir`, NOT `cwd` (Codex major, PR #269 round 3). `cd` is tracked
        # a few lines up precisely because a chained command can move repos
        # mid-line, and _push_verdict below already asked in the tracked
        # directory. The merge side did not, so
        #     cd /other/repo && gh pr merge 9 --squash
        # looked up the receipt in the ORIGINAL repo: a green receipt for PR 9
        # here authorized merging a different PR 9 over there. Two neighbouring
        # calls, one rule, and only one of them was asking in the right place.
        reason = _merge_verdict(seg, cur_dir, note)
        if reason:
            return "deny", reason
        reason = _push_verdict(seg, cur_dir)
        if reason:
            return "deny", reason

    if not parsed and "--admin" in command and re.search(r"\bpr\s+merge\b", command):
        return "deny", ("`gh pr merge --admin` appears in a command this gate could "
                        "not tokenize (unbalanced quote). Refusing rather than "
                        "guessing.")
    return "allow", ""


REMEDY = (
    "  Let the machinery merge it:  gh pr merge --auto --squash <n>\n"
    "  If GitHub refuses --auto because the PR is already clean, run\n"
    "    gh pr merge --squash <n>\n"
    "  which this gate allows once GitHub reports every required check green on\n"
    "  the PR head (ASK-5997).\n"
    "  GitHub then merges it itself once 'validate' and 'kipi/reviewer-approved' "
    "are green. No human in the loop, which is the point.\n"
    "  If a check is wrong, fix the check. Do not route around it."
)


def _in_jurisdiction(command: str) -> bool:
    """Does this command reach for something this gate governs?

    RAW SUBSTRINGS, NO TOKENIZING, ON PURPOSE. This runs only after the real
    classifier has already crashed, and the classifier crashed while tokenizing.
    A jurisdiction test that could raise the same way would put the error path
    back inside the bug it exists to survive.

    Deliberately broad, matching the trigger philosophy _merge_verdict already
    states: over-triggering costs a rephrase, under-triggering costs an unchecked
    merge into main. On the crash path the command is anomalous anyway.
    """
    low = command.lower()
    return ("merge" in low and "gh" in low) or "push" in low


def _crash_verdict(command: str) -> tuple[str, str]:
    """What this gate does when its own classifier raises.

    ## The decision, encoded rather than left to luck (ASK-1179)

    Before this existed, classify() was called OUTSIDE main()'s try/except and
    every path in main() returned 0. The deny travels by print(json.dumps(...)),
    NOT by an exit code, so an exception before that print emitted no deny JSON
    and blocked nothing. A NameError in _merge_verdict therefore turned the plain
    squash merge with no auto flag -- an immediate merge that waits for no check,
    the single form this gate exists to refuse -- into a silent allow. Measured
    2026-08-30 through this hook's own stdin: EXIT=1, empty stdout, no deny.

    A gate whose error path does not deny reports success by construction.

    ## Why not deny on EVERY exception

    The PreToolUse matcher is Bash, so this runs on every shell command in the
    session. A blanket deny would let one classifier bug brick every command,
    including the ones needed to fix it.

    So the split is by JURISDICTION, not by luck: a command that reaches for a
    merge or a push and cannot be classified is DENIED, because "I could not
    tell" and "it is safe" are different answers and only one of them is honest.
    Anything else is allowed, since this gate never had an opinion on it -- but
    the traceback goes to stderr either way, because the failure mode being
    repaired here is a gate that broke quietly.
    """
    traceback.print_exc(file=sys.stderr)
    if _in_jurisdiction(command):
        return "deny", ("this gate CRASHED while classifying a command that reaches "
                        "for a merge or a push, so it cannot say the command is "
                        "safe. Refusing rather than guessing.\n  " + _SAFE_SHAPE)
    return "allow", ""


def _crash_jurisdiction(payload: dict) -> bool:
    """_in_jurisdiction over a raw hook payload, for a crash OUTSIDE classify().

    classify() already has its own crash path above. This covers everything else
    main() does -- payload handling, the verdict print -- so nothing raised
    inside main() can reach an allow on a merge or a push (ASK-1180).
    NOT covered: an exception at MODULE import, before the wrapper exists. That
    still exits 1, which is an allow (PR #427 round 2). Keep module scope free of
    anything that can raise.
    """
    if payload.get("tool_name") != "Bash":
        return False
    return _in_jurisdiction(str((payload.get("tool_input") or {}).get("command") or ""))


_answered = threading.Lock()  # held by whoever gives the answer, so there is only one


def _deny(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": f"merge-bypass-gate: {reason}"
                                    + ("" if isinstance(reason, _OwnStep) else f"\n{REMEDY}"),
    }}), flush=True)


def _answer_in_time(command: str) -> None:
    """Answer for a decision that is still out at the deadline, and end the process.

    One clock over everything, because the budgets inside do not add up: git has 3 s a call, a killed
    child a second more. A command this gate does not govern passes, as after a crash.
    """
    if not _answered.acquire(blocking=False):
        return
    if _in_jurisdiction(command):
        _deny(_OwnStep(_TIME_IS_UP))
    os._exit(0)  # the main thread may sit in the call that hangs


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    if payload.get("tool_name") != "Bash":
        return 0
    command = (payload.get("tool_input") or {}).get("command") or ""
    cwd = payload.get("cwd") or os.getcwd()
    _ask_order[0] = payload.get("sender_asks_order_gate") is not True

    if _hook_began[0]:
        left = _hook_began[0] + _ANSWER_TIMEOUT_S - time.monotonic()
        watch = threading.Timer(max(0.0, left), _answer_in_time, [str(command)])
        watch.daemon = True
        watch.start()
    try:
        decision, reason = classify(command, cwd)
    except Exception:  # noqa: BLE001
        decision, reason = _crash_verdict(command)
    if _hook_began[0]:
        _answered.acquire()
    if decision == "allow":
        if _notes:
            # No permissionDecision: a note must not approve what the other gates still judge.
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                     "additionalContext": _notes[0]}}))
        return 0

    _deny(reason)
    return 0


if __name__ == "__main__":
    _hook_began[0] = _FIRST_LINE
    try:
        from hook_fail_closed import run as _fail_closed
    except Exception:  # noqa: BLE001
        def _fail_closed(call, gate, in_jurisdiction):
            # ASK-1180: hook_fail_closed.py is missing. The gate still RUNS, and
            # the same crash rule applies inline, so deleting one shared file
            # neither reopens this gate nor changes a single normal verdict.
            import io
            import traceback
            raw = sys.stdin.read()
            sys.stdin = io.StringIO(raw)
            try:
                rc = call()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                # Same rule as hook_fail_closed._payload: an unparseable payload
                # is {} (nothing to judge), NOT "cannot tell". Refusing here
                # blocked every Bash call while the helper allowed (PR #427 r3).
                try:
                    p = json.loads(raw) if raw.strip() else {}
                except Exception:  # noqa: BLE001
                    p = {}
                try:
                    inside = bool(in_jurisdiction(p if isinstance(p, dict) else {}))
                except Exception:  # noqa: BLE001
                    inside = True
                sys.stderr.write(gate + ": crashed, fail-closed helper missing; "
                                 + ("refusing (ASK-1180)\n" if inside else "allowed\n"))
                return 2 if inside else 0
            return 0 if rc is None else rc
    sys.exit(_fail_closed(main, gate="merge-bypass-gate",
                          in_jurisdiction=_crash_jurisdiction))
