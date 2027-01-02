#!/usr/bin/env python3
"""bedrock_review.py -- one review (or a reachability probe) on a Bedrock model (ASK-7393).

RULE-2026-12-19-ROUTE puts Kimi K3.1 on Bedrock third in the review chain, after the
two Codex logins. This is how that link runs. fleet-run.sh is its only caller.

    bedrock_review.py review --model us.moonshotai.kimi-k3.1 --prompt-file F [--context-dir D]
    bedrock_review.py review --model ... --prompt-file F --context-dir D --tree T   (with a shell)
    bedrock_review.py build  --model us.moonshotai.kimi-k3.1 --prompt-file F --tree T
    bedrock_review.py probe  --model us.amazon.ergo-1.0

review prints the model's text on stdout, exit 0. The text is judged by the same
review_is_usable the other engines go through, so this file never decides a verdict.
probe sends a one-word turn and exits 0 when the model answered, 75 when it did not.

WHY CONVERSE AND NOT OPENCODE: Kimi through `opencode run` returned "The provided
request is not valid" on 2026-12-19, while `aws bedrock-runtime converse` on the
same profile answered. WHY THE AWS CLI AND NOT BOTO3: boto3 is not installed on the
fleet's python, and the CLI is (aws-cli 2.34); a new dependency is a new way to break.

WHY THE CONTEXT IS INLINED: the Converse call has no tools, so it cannot open
pr.diff the way Codex and Claude do. The PR context the reviewer fetched is
appended to the prompt, capped, and a cut says so in the text so the model knows.

Profile and region come from model-routing.json (model_route.py bedrock), never a
literal here. Test seam: KIPI_AWS_BIN (a fake aws that records its input).
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Kimi K3.1's window is far larger; the cap keeps one huge generated diff from
# turning a review into a timeout. Measured: the largest pr.diff in
# ~/.config/kipi/pr-reviews context dirs this month was under 300 KB.
CONTEXT_CAP = 400_000
# pr.txt is `gh pr view`: the title and description, so Kimi can judge the change
# against its stated goal (PR #1281 round 1, major). Kimi has no file tools, so
# repository files beyond the diff never reach it; that limit is why fleet-run.sh
# gives this seat text-only changes and refuses code (ASK-7844).
CONTEXT_FILES = ("pr.txt", "pr.files", "pr.diff")
EXIT_UNREACHABLE = 75

# WITH A SHELL (ASK-7844). Founder, 2026-12-23: "we should have kimi work as it should and
# replace opus when its supposed to". Kimi through opencode is refused ("The model rejected
# this prompt"), so the loop is here: Converse with one tool, bash, in a closed box. The box is
# macOS sandbox-exec: no network, no read of the home folder but the review tree, the context
# folder and git's own store, writes in the tree and a scratch folder. The environment is built
# from nothing, so no key or login reaches a command. fleet-run.sh passes --tree only when the
# seat's test receipt says so (model_route.py seat_has_tools); a box that does not hold is an
# exit 75 (Box.holds, run before every review; tests/test_kimi_box.py), and the chain goes on to Opus.
# 2100 s ends before the 2400 s bound of pr-review-agent.sh: it says itself that time ran out.
MAX_TURNS, REVIEW_SECONDS, COMMAND_SECONDS, OUTPUT_CAP = 70, 2100, 180, 14_000
CPU_SECONDS = 900   # for each program, so one that outlives its command does not work on for ever
BASH_TOOL = {"tools": [{"toolSpec": {
    "name": "bash", "description": "Run one bash command in the review tree; returns exit code and output.",
    "inputSchema": {"json": {"type": "object", "properties": {"command": {"type": "string"}},
                             "required": ["command"]}}}}]}
# The tree is read-only: the seat after Kimi reads the same one in the same run (PR #1622 round 2).
TOOLS_NOTE = ("\n\nYour one tool is bash. It runs in {tree}, the pull request's head, which is "
              "read-only. Only $TMPDIR is writable; for a copy to change: mkdir $TMPDIR/copy && git "
              "archive HEAD | tar -x -C $TMPDIR/copy. There is no network and no home folder. Use it: read the code, and run a "
              "reproducer for every blocker or major.")


def _bedrock() -> tuple[str, str]:
    r = subprocess.run([sys.executable, str(HERE / "model_route.py"), "bedrock"],
                       capture_output=True, text=True)
    if r.returncode != 0 or len(r.stdout.split()) != 2:
        raise RuntimeError("model_route.py has no routes.bedrock row: " + r.stderr.strip()[:200])
    sys.stderr.write(r.stderr)   # why the account is the dead one, when it is (PR 1787)
    profile, region = r.stdout.split()
    return profile, region


# THE PROMPT IS WRITTEN FOR A REVIEWER WITH TOOLS (ASK-7446). Codex can run the
# tests it asks for; Kimi on Converse cannot. On 2026-12-19 Kimi answered PRs
# #1288, #1289 and chief #680 with one sentence ("I'll inspect ... run the tests")
# and stopped, so every Codex outage fell to the degraded Opus seat. This
# preamble goes first so the instructions below it read as context, not steps.
NO_TOOLS_PREAMBLE = (
    "You are reviewing a text-only change and you have NO tools: you cannot run "
    "commands, run tests, or open files. Everything you can see is in this message. "
    "Where the instructions below ask you to run or open something, judge from the "
    "inlined PR text instead and say what you could not verify. Do not describe a "
    "plan or what you will do. Write the complete review now, in the exact output "
    "format the instructions require, including the VERDICT line and, last, the FINDINGS block.\n\n"
)


def build_prompt(prompt: str, context_dir: str | None) -> str:
    prompt = NO_TOOLS_PREAMBLE + prompt
    if not context_dir:
        return prompt
    parts, used = [prompt], 0
    for name in CONTEXT_FILES:
        f = Path(context_dir) / name
        if not f.is_file():
            continue
        body = f.read_text(errors="replace")
        room = CONTEXT_CAP - used
        if room <= 0:
            parts.append(f"\n\n=== {name}: OMITTED, the inline context cap of {CONTEXT_CAP} chars was reached ===")
            continue
        cut = len(body) > room
        body = body[:room]
        used += len(body)
        parts.append(f"\n\n=== {name} (inlined by bedrock_review.py; you have no file tools) ===\n{body}")
        if cut:
            parts.append(f"\n=== {name} CUT at {CONTEXT_CAP} chars total; review only what is shown and say so ===")
    return "".join(parts)


def converse(model: str, text: str, max_tokens: int, timeout: int) -> str:
    return _text(_turn({"modelId": model,
                        "messages": [{"role": "user", "content": [{"text": text}]}],
                        "inferenceConfig": {"maxTokens": max_tokens}}, timeout))


def _text(out: dict) -> str:
    blocks = ((out.get("output") or {}).get("message") or {}).get("content") or []
    return "".join(b.get("text", "") for b in blocks)


# inputTokens leaves the cached part out: a build of 17 commands said "126 tokens in".
USED = {"inputTokens": 0, "cacheReadInputTokens": 0, "cacheWriteInputTokens": 0, "outputTokens": 0}
CALLS = UNKNOWN_CALLS = 0
VERB = "review"


def _line_one(model: str, ran: int) -> str:
    """Line 1 of every answer. review-rounds.py had_tools() reads the commands from it."""
    if UNKNOWN_CALLS:
        return f"bedrock_review: {model} ran {ran} commands, tokens unknown for {UNKNOWN_CALLS} of {CALLS} calls\n"
    return (f"bedrock_review: {model} ran {ran} commands, {sum(USED.values()) - USED['outputTokens']} tokens in "
            f"({USED['cacheReadInputTokens']} from the cache), {USED['outputTokens']} out\n")


def _tokens(model: str, out: dict | None) -> None:
    """Journal one call; absent or malformed usage is unknown, never a free call."""
    global CALLS, UNKNOWN_CALLS
    usage = out.get("usage") if isinstance(out, dict) else None
    usage = usage if isinstance(usage, dict) else {}
    missing = object()
    values = [usage.get(k, missing) for k in USED]
    known = (type(values[0]) is int and type(values[3]) is int
             and all(v is missing or type(v) is int for v in values[1:3]))
    counts = [0 if v is missing else v for v in values] if known else ["unknown"] * 4
    CALLS += 1
    if known:
        for k, v in zip(USED, counts):
            USED[k] += v
    else:
        UNKNOWN_CALLS += 1
    state = os.environ.get("KIPI_STATE_DIR")
    # A stand-in without an explicit state folder must never enter the real daily sum.
    if "KIPI_AWS_BIN" in os.environ and not state:
        return
    folder = Path(state) if state else Path.home() / ".config" / "kipi"
    line = (f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} tokens model={model} verb={VERB} "
            f"in={counts[0]} cache_read={counts[1]} cache_write={counts[2]} out={counts[3]}\n")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "fleet-run.log").open("a") as fh:  # one append, so concurrent calls cannot interleave
            fh.write(line)
    except OSError as exc:
        print(f"bedrock_review: could not write the token log: {exc}", file=sys.stderr)


def _turn(req: dict, timeout: int) -> dict:
    profile, region = _bedrock()
    aws = os.environ.get("KIPI_AWS_BIN", "aws")
    # A file, not argv: a 400 KB diff on a command line hits ARG_MAX.
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(req, fh)
        req_path = fh.name
    try:
        r = subprocess.run([aws, "bedrock-runtime", "converse", "--profile", profile,
                            "--region", region, "--cli-input-json", f"file://{req_path}",
                            "--output", "json",
                            # The CLI's own read timeout is 60 s. A full review with the
                            # NO_TOOLS_PREAMBLE writes for longer and was cut by it
                            # (ASK-7446, measured on PR #1289); our subprocess timeout
                            # is the real bound.
                            "--cli-read-timeout", str(timeout)],
                           capture_output=True, text=True, timeout=timeout)
    except (subprocess.SubprocessError, SystemExit):
        _tokens(req["modelId"], None)  # a timed-out or TERM-cut call may already have spent tokens
        raise
    finally:
        os.unlink(req_path)
    if r.returncode != 0:
        # The service refused before use; other failures may have spent tokens.
        if "An error occurred (" not in r.stderr + r.stdout:
            _tokens(req["modelId"], None)
        raise RuntimeError(f"converse exited {r.returncode}: {r.stderr.strip()[:300]}")
    try:
        out = json.loads(r.stdout)
    except ValueError:
        _tokens(req["modelId"], None)
        raise
    _tokens(req["modelId"], out)
    return out


BUILD_NOTE = (
    "\n\nYour one tool is bash. It runs in {tree}, the checkout for this ticket. Change the files there "
    "directly. Do not commit, push or open a pull request: the worker does that after you. A change in "
    ".claude/ or .git is thrown away. There is no network and no home folder; $TMPDIR is writable. Read the code first, "
    "make the change, run the ticket's required check, then end with a short summary of what you changed "
    "and the output of that check.")
# 3 of 114 reads ended with no verdict by 2026-12-24 (PR 1508: 70 commands, 8 minutes; PR 1554: 37
# minutes). They were told to write, but their commands still ran, and nobody told them the time.
LAST_SECONDS = 420   # a command that starts just before may take 180 of them
# The one text and, in not_all_read, the one check for each reader at its limit: Kimi here, the Claude
# reader through the `limit` verb (ASK-7973).
LIMIT_TEXT = ("Your time is over. Run no more commands: none runs now. Write the complete review in the required format, "
              "from what you have read and run. Right before the FINDINGS block write one line `NOT READ: ` with each "
              "changed file you did not read, or `NOT READ: none`.")
LAST_TURNS = (LIMIT_TEXT, "Few turns are left. Leave the files in a working state now and write the summary.")
# 1500 s ends before the worker's 1800 s, so the worker still commits what is there.
BUILD_TURNS, BUILD_SECONDS = 120, 1500


class Box:
    """One closed folder for the commands of one review."""

    def __init__(self, tree: str, context_dir: str, tmp: str, build: bool = False):
        self.tree, self.tmp = str(Path(tree).resolve()), str(Path(tmp).resolve())
        git = subprocess.run(["git", "-C", self.tree, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                             capture_output=True, text=True).stdout.strip()
        reads = [self.tree, self.tmp] + ([str(Path(context_dir).resolve())] if context_dir else []) + ([git] if git else [])
        allow = " ".join(f'(subpath "{p}")' for p in reads)
        self.mark = f"kipi.box.{uuid.uuid4().hex}"   # a name only this box may ask for: left() knows its programs by it
        self.profile = f"""(version 1)
(allow default)
(deny network*)
(deny file-read* (subpath "/Users") (subpath "/private/tmp") (subpath "/private/var/folders") (subpath "/Volumes"))
(allow file-read* {allow})
(allow file-read-metadata)
(deny file-write*)
(allow file-write* (subpath "{self.tmp}") (literal "/dev/null") (literal "/dev/zero")
  (literal "/dev/stdout") (literal "/dev/stderr") (literal "/dev/dtracehelper") (subpath "/dev/fd"))
(deny file-write-flags)
(deny file-read-data (regex #"^/dev/(tty|pty|cu)"))
{f'(allow file-write* (subpath "{self.tree}")) (deny file-write* (subpath "{self.tree}/.claude") (subpath "{self.tree}/.git"))' if build else ""}
(deny mach-lookup)
(allow mach-lookup (global-name "{self.mark}") (global-name "com.apple.system.opendirectoryd.libinfo")
  (global-name "com.apple.system.notification_center") (global-name "com.apple.system.logger"))
(deny signal)
(allow signal (target same-sandbox))
(deny ipc-sysv*)
(deny ipc-posix-shm-write*)
(deny process-exec (literal "/usr/bin/pkill") (literal "/usr/bin/killall") (literal "/usr/bin/crontab")
  (literal "/usr/bin/at") (literal "/usr/bin/batch") (literal "/bin/launchctl") (literal "/usr/bin/open"))
"""
        # LC_CTYPE: git grep over pictures took gigabytes without it (git-low-memory.sh, ASK-7562). The
        # wrapper is not in the box, so here it holds for every pattern: [é] matches a byte, not a letter.
        self.env = {"PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": self.tmp, "TMPDIR": self.tmp,
                    "LANG": "en_US.UTF-8", "LC_CTYPE": "C", "PYTHONDONTWRITEBYTECODE": "1", "KIPI_LINEAR_API_URL": "http://127.0.0.1:9/",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

    def carry(self, tree: str) -> None:
        """What a build changed goes from its copy into the ticket's tree, once, by a box of its own.
        The build never writes in the tree itself: a program that outlives it would change what the
        worker commits, or the next try (PR #1650 round 1). .claude and .git stay as they were."""
        rc, out = Box(tree, None, self.tmp, True).run(
            f"rsync -a --checksum --delete --exclude=/.git --exclude=/.claude {shlex.quote(self.tree)}/ ./", 300)
        if rc != 0:
            raise RuntimeError(f"the build could not be put in the tree: {out.strip()[-200:]}")

    def left(self) -> list[int]:
        """The programs of this box that still run. One that calls setsid leaves its command's
        group, so killpg misses it (measured 2026-12-24). It is counted and named, not stopped:
        it can write nowhere the next reader looks, and CPU_SECONDS ends its work. The question to
        the kernel is about the mark: allowed this name and refused another one is this box."""
        ask = ctypes.CDLL("/usr/lib/libsandbox.1.dylib").sandbox_check
        ask.argtypes, ask.restype = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int], ctypes.c_int

        def refused(pid, name):   # 2: a global name; 0x40000000: no line in the system log
            return ask(pid, b"mach-lookup", 2 | 0x40000000, ctypes.c_char_p(name.encode()))
        pids = subprocess.run(["/bin/ps", "-axo", "pid="], capture_output=True, text=True).stdout.split()
        return [p for p in map(int, pids) if refused(p, self.mark) == 0 and refused(p, self.mark + ".no") == 1]

    def remove(self) -> None:
        """The folder goes, also when a command closed a folder in it. chmod -R follows no link."""
        shutil.rmtree(self.tmp, ignore_errors=True)
        if os.path.exists(self.tmp):
            subprocess.run(["/bin/chmod", "-R", "u+rwx", self.tmp], capture_output=True)
            shutil.rmtree(self.tmp, ignore_errors=True)

    def run(self, cmd: str, seconds: int = COMMAND_SECONDS) -> tuple[int, str]:
        p = subprocess.Popen([os.environ.get("KIPI_SANDBOX_BIN", "/usr/bin/sandbox-exec"), "-p" + self.profile,
                              "/bin/bash", "-c", f"ulimit -c 0 -t {CPU_SECONDS}\n{cmd}"], cwd=self.tree, env=self.env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                             start_new_session=True)
        try:
            out, _ = p.communicate(timeout=seconds)
            rc = p.returncode
        except subprocess.TimeoutExpired:
            out, rc = f"(stopped after {seconds} s)", 124
        finally:
            # The whole session, also after a clean exit: a child left in the background
            # would outlive the review (the Mac ran out of processor time on 2026-12-23).
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        if len(out) > OUTPUT_CAP:
            out = out[:OUTPUT_CAP // 2] + f"\n[... {len(out) - OUTPUT_CAP} characters cut ...]\n" + out[-OUTPUT_CAP // 2:]
        return rc, out

    def holds(self) -> str:
        """"" when the box is closed and usable, else what is wrong. Asked before the model is."""
        if self.run("true", 20)[0] != 0:
            return "sandbox-exec does not start"
        if self.run(f'ls "{Path.home()}"', 20)[0] == 0:
            return "the home folder is readable"
        if self.run(f'touch "{Path.home()}/.kipi-box-probe"', 20)[0] == 0:
            return "the home folder is writable"
        if self.run("exec 3<>/dev/tcp/1.1.1.1/443", 20)[0] == 0:
            return "the network is open"
        # Measured 2026-12-23: a box without the signal rule stopped another process of the Mac.
        if self.run(f"kill -0 {os.getpid()}", 20)[0] == 0:
            return "other processes can be signalled"
        try:
            self.left()
        except (OSError, AttributeError) as exc:
            return f"its programs cannot be counted: {exc}"
        return "" if self.run('echo x > "$TMPDIR/probe" && ls . > /dev/null', 20)[0] == 0 else "its own folder is closed"


# The script a builder answers a finding with, and what it imports.
ANSWER_SCRIPT = ("issue_findings.py", "same_fault.py", "review_discipline.py")
ANSWER_NOTE = ("\n\nTHIS CHECKOUT IS A COPY WITH A GIT OF ITS OWN, and an answer is taken only when the repair is committed. So after "
               "your last edit and check run `git add -A && git commit -qm repair` here, then answer each finding with its command above, "
               "in this same run: accepted or rejected, never deferred, for the ledger of deferrals is not here. Every line that says "
               "not to commit means the ticket's branch: the worker makes that commit.")


def lend_answer_script(prompt: str, copy: str, tmp: str) -> str:
    """The worker's prompt names the answer script by its path in the jobs' copy, which the box does not read. On
    PR 1915 (2026-12-30) that was refused three times; hours later Kimi tried the tree's own copy by itself, and that
    one wrote the answer and then died on the shared spillover ledger. So whether it worked was the model's luck.
    Now the build gets its own copy of the script, and the box stays as closed as it was. What a build does to that
    copy counts for nothing: the worker asks its own script (`unready`) after its own commit. The build's copy of
    the tree gets a git of its own, gone with the box: an `accepted` answer needs a committed repair, and the
    script looks for the ledger where the git is. The answer names the files' content, the same in the worker's commit."""
    named = r"'/[^'\n]*/plugins/kipi-dsse/scripts/issue_findings\.py'"
    if not re.search(named, prompt):
        return prompt
    lent = Path(tmp) / "answer"
    lent.mkdir()
    for name in ANSWER_SCRIPT:   # by its place beside this file, never by the path in the prompt: a ticket's text is in there too
        shutil.copy(HERE.parents[2] / "plugins/kipi-dsse/scripts" / name, lent)
    dot, own = Path(copy) / ".git", Path(tmp) / "git"
    if dot.is_file():
        def git(*args):
            return subprocess.run(["git", "-C", copy, *args], check=True, capture_output=True, text=True, timeout=120).stdout.strip()
        index = git("rev-parse", "--path-format=absolute", "--git-path", "index")
        git("clone", "-q", "--mirror", "--shared", copy, str(own))
        shutil.copy(index, own / "index")
        git("--git-dir", str(own), "config", "core.bare", "false")
        dot.unlink()
        own.rename(dot)
    return re.sub(named, lambda _: f"'{lent / ANSWER_SCRIPT[0]}'", prompt) + ANSWER_NOTE


def not_all_read(text: str) -> str:
    """Why an approval from a read that was cut short is not taken, else "". A blocker or major stands."""
    rows = re.findall(r"^FINDINGS:\n(.*?)^END FINDINGS", text, re.S | re.M)
    if rows and re.search(r"^\s*(blocker|major)\s*\|", rows[-1], re.M | re.I):
        return ""
    said = re.findall(r"^\W*NOT READ:\W*(.*?)\W*$", text, re.M | re.I)
    return "" if said and said[-1].lower() == "none" else f"approved, but not read: {said[-1] if said else 'it does not say'}"


def review_with_tools(model: str, prompt: str, box: Box, seconds: int = REVIEW_SECONDS, note: str = TOOLS_NOTE,
                      turns: int = MAX_TURNS) -> tuple[str, int]:
    """-> (the review text, commands run). The model runs commands until it stops asking."""
    msgs = [{"role": "user", "content": [{"text": prompt + note.format(tree=box.tree)}]}]
    end, ran, last, build = time.time() + seconds, 0, False, note is BUILD_NOTE
    for turn in range(turns):
        left = int(end - time.time())
        if left <= 0:
            raise RuntimeError(f"no review after {seconds} s and {ran} commands")
        # No cachePoint: Bedrock refuses it for Kimi K3.1 (ValidationException, 2026-12-23).
        out = _turn({"modelId": model, "messages": msgs, "inferenceConfig": {"maxTokens": 16000},
                     "toolConfig": BASH_TOOL}, min(left, 600) + 5)
        msg = (out.get("output") or {}).get("message") or {}
        msgs.append(msg)
        if out.get("stopReason") != "tool_use":
            if not ran:   # PR 1569 merged on a reading of the diff alone
                raise RuntimeError("it ran no command")
            text = _text(out)
            if last and not build and not_all_read(text):
                raise RuntimeError(f"cut short after {ran} commands, {not_all_read(text)}")
            return text, ran
        results = []
        for b in msg.get("content") or []:
            if "toolUse" not in b:
                continue
            # Asked again for each command: the model's own turn can take 10 minutes (PR #1699 review).
            last = last or end - time.time() < LAST_SECONDS
            if last and not build:
                results.append({"toolResult": {"toolUseId": b["toolUse"]["toolUseId"], "content": [{"text": "not run"}]}})
                continue
            ran += 1
            rc, text = box.run(str((b["toolUse"].get("input") or {}).get("command") or ""),
                               max(1, min(COMMAND_SECONDS, int(end - time.time()))))
            results.append({"toolResult": {"toolUseId": b["toolUse"]["toolUseId"],
                                           "content": [{"text": f"exit {rc}\n{text}"}]}})
        last = turn >= turns - 4 or end - time.time() < LAST_SECONDS
        if last:
            results.append({"text": LAST_TURNS[build]})
        msgs.append({"role": "user", "content": results})
    raise RuntimeError(f"no end after {turns} turns and {ran} commands")


def main(argv=None) -> int:
    global VERB
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="verb", required=True)
    r = sub.add_parser("review")
    r.add_argument("--model", required=True)
    r.add_argument("--prompt-file", required=True)
    r.add_argument("--context-dir")
    r.add_argument("--tree", help="review with a shell, closed in this folder")
    r.add_argument("--timeout", type=int, default=1800)
    q = sub.add_parser("ask", help="one question with no change behind it: no tools, no tree, never a review")
    q.add_argument("--model", required=True)
    q.add_argument("--prompt-file", required=True)
    q.set_defaults(context_dir=None, tree=None, timeout=600)
    b = sub.add_parser("build")
    b.add_argument("--model", required=True)
    b.add_argument("--prompt-file", required=True)
    b.add_argument("--tree", required=True)
    b.add_argument("--seconds", type=int, default=BUILD_SECONDS, help="what is left of the caller's clock")
    b.set_defaults(context_dir=None)
    lim = sub.add_parser("limit", help="the text for a reader at its limit; with --review: why its approval is not taken")
    lim.add_argument("--review")
    p = sub.add_parser("probe")
    p.add_argument("--model", required=True)
    p.add_argument("--timeout", type=int, default=60)
    a = ap.parse_args(argv)
    VERB = a.verb
    if a.verb == "limit":
        try:
            print(not_all_read(Path(a.review).read_text(errors="replace")) if a.review else LIMIT_TEXT)
        except OSError as exc:
            print(f"the review cannot be read: {exc}")
            return 2
        return 0
    # A stop during a call must reach _turn, which writes that call as unknown. A tree sets its own below.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        if a.verb == "probe":
            # 512, not 8: Kimi and Ergo answer with a reasoning block first, and a budget
            # too small for it comes back "The provided request is not valid" -- the same
            # words opencode printed, measured 2026-12-19 (8 refused, 512 and 16000 answered).
            converse(a.model, "Reply with the single word OK.", 512, a.timeout)
            return 0
        if a.tree:
            # A stop from outside must still reach the finally below, or the folder stays (PR #1622).
            # Once: linear-worker.sh sends TERM to the group twice, a moment apart.
            def deaf():   # not SIG_IGN, which the programs started after it would inherit
                signal.signal(signal.SIGTERM, lambda *_: None)

            def stop(*_):
                deaf()
                sys.exit(143)
            signal.signal(signal.SIGTERM, stop)
            box, build = Box(a.tree, a.context_dir, tempfile.mkdtemp(prefix="kimi-box.")), a.verb == "build"
            try:
                wrong = box.holds()
                if wrong:
                    raise RuntimeError(f"no tools, so no {a.verb} of code: {wrong}")
                prompt = Path(a.prompt_file).read_text(errors="replace")
                if build:
                    tree, copy = box.tree, os.path.join(box.tmp, "tree")
                    # c: a clone on APFS, so a copy of this repo is 2 seconds and no disk. Linux has no such letter.
                    subprocess.run(["cp", "-Rpc" if sys.platform == "darwin" else "-Rp", tree, copy],
                                   check=True, capture_output=True, timeout=300)
                    box = Box(copy, None, box.tmp)   # before the next line, which takes the way to the shared git out of the copy
                    prompt = lend_answer_script(prompt, copy, box.tmp)
                    try:
                        answer, ran = review_with_tools(a.model, prompt.replace(tree, copy).replace(a.tree, copy), box,
                                                        min(BUILD_SECONDS, a.seconds), BUILD_NOTE, BUILD_TURNS)
                    finally:
                        # Time ran out: the worker commits what is there. Not after a TERM: KILL follows in
                        # 5 s, the copy took longer (load 74, 2026-12-24), and rsync would outlive this and
                        # write under the next run. fleet-run.sh gives a build an end before that clock.
                        if not isinstance(sys.exc_info()[1], SystemExit):
                            deaf()
                            box.carry(tree)
                    answer = answer.replace(copy, tree)
                    # stderr too: there diff names a folder that is gone as a whole.
                    lost = subprocess.run(["diff", "-rq", ".claude", os.path.join(copy, ".claude")], cwd=tree, text=True,
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout.replace(copy, "the build's copy").strip()
                    if lost and any(os.path.exists(os.path.join(d, ".claude")) for d in (tree, copy)):   # said to the worker's log, or the summary claims a change nobody has
                        answer += "\n\nNOT KEPT, a build here may not change .claude/:\n" + lost
                else:
                    answer, ran = review_with_tools(a.model, prompt, box)
                left = box.left()
                if left:
                    print(f"bedrock_review: still running after the {a.verb}, with nowhere to write: {left}", file=sys.stderr)
            finally:
                box.remove()
            if answer.strip():
                print(_line_one(a.model, ran))
                print(answer)
                return 0
            raise RuntimeError(f"no text after {ran} commands")
        text = Path(a.prompt_file).read_text(errors="replace")
        text = text if a.verb == "ask" else build_prompt(text, a.context_dir)
        answer = converse(a.model, text, 16000, a.timeout)
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"bedrock_review: {a.model} did not answer: {exc}", file=sys.stderr)
        return EXIT_UNREACHABLE
    if not answer.strip():
        print(f"bedrock_review: {a.model} answered with no text", file=sys.stderr)
        return EXIT_UNREACHABLE
    print(_line_one(a.model, 0))
    print(answer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
