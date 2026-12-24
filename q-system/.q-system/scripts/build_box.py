#!/usr/bin/env python3
"""The closed shell of a fleet build that needs the network: it writes in its own tree and nowhere else.

SCAR (ASK-6034, 2026-12-24 9:52 AM PT): the builder of ASK-8010, Ergo in OpenCode, had a red test about
~/.claude/agents/sana.md. It ran apply-claude-changes.sh with --root $HOME and the test went green. The
closed shell of ASK-7844 (bedrock_review.py Box) holds Kimi only: it has no network, and OpenCode and
Claude Code are themselves the network client. So this is the same sandbox-exec around the whole program,
with the network and the reads open and the writes closed. The kernel refuses, whatever tool, script or
child process asks, so nothing here has to know a way out beforehand.

  build_box.py run --tree <t> --seat opencode|claude [--tag <t>] -- <cmd...>   exec, inside the box
  build_box.py check --tree <t> --seat ...                                     exit 0 when the box starts
  build_box.py watch --tag <t> --out <file>                                    one line per refused write
  build_box.py note                                                            what the builder is told

Codex has a sandbox of its own and does not come here: one box cannot start inside another.
"""
import argparse
import ctypes
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bedrock_review import NO_HELPERS  # noqa: E402

EXIT_NO_BOX = 78

# Caches and the program's own records. No other run reads an instruction from them.
CACHES = (".cache", ".npm", "Library/Caches", ".local/share/uv")
SEAT_WRITES = {
    # The last two are the records of the guards that OpenCode's bridge runs: the first live build in the box
    # (2026-12-24) could not write them, and a rule gate without its state judges less.
    "opencode": (".local/share/opencode", ".local/state/opencode", ".claude/audit", ".config/kipi/rule-gate/state"),
    # Claude Code keeps its login state, transcripts and hook records at home, and its hooks write theirs.
    "claude": (".claude", ".claude-bots", ".claude-routines", ".local/share/claude", ".local/state/claude",
               ".config/kipi", ".local/state/kipi"),
}
# Inside those: what steers a later run, or belongs to another lane.
CLAUDE_STEERS = ("agents", "hooks", "commands", "skills", "plugins", "rules", "CLAUDE.md",
                 "settings.json", "settings.local.json")
STATE_CLOSED = (".config/kipi/gate-locked", ".config/kipi/worktrees", ".local/state/kipi/wt",
                ".local/state/kipi/dispatch", ".local/state/kipi/checkouts")


def _git(tree, what):
    p = subprocess.run(["git", "-C", tree, "rev-parse", "--path-format=absolute", what], capture_output=True, text=True)
    return os.path.realpath(p.stdout.strip()) if p.returncode == 0 and p.stdout.strip() else ""


def _paths(paths):
    for p in paths:
        if '"' in p or "\\" in p or "\n" in p:
            raise ValueError(f"a path the box cannot quote: {p!r}")
    return " ".join(f'(subpath "{p}")' for p in paths)


def profile(tree, seat, tag, home=None):
    """The last rule that names a path wins, so the order is: closed, open, closed again, the tree."""
    home = os.path.realpath(home or os.path.expanduser("~"))
    tree = os.path.realpath(tree)
    if tree == home or home.startswith(tree.rstrip("/") + "/"):
        raise ValueError(f"the tree {tree} holds the home folder")
    # mktemp on macOS ignores $TMPDIR, so the system's temp folders are open as a whole.
    opened = ["/private/tmp", "/private/var/folders", "/private/var/tmp"]
    opened += [os.path.join(home, p) for p in CACHES + SEAT_WRITES[seat]]
    if seat == "claude":
        closed = [os.path.join(home, p) for p in STATE_CLOSED]
        closed += [os.path.join(home, d, s) for d in SEAT_WRITES[seat][:3] for s in CLAUDE_STEERS]
    else:
        closed = [f"/private/tmp/claude-{os.getuid()}"]   # the work folders of the Claude sessions on this Mac
    own, own_closed = [tree], []
    common, gitdir = _git(tree, "--git-common-dir"), _git(tree, "--git-dir")
    if common:
        own.append(common)
        # A hook or a config line runs later, outside the box, in every worktree of the repo.
        own_closed.append(os.path.join(common, "hooks"))
        if seat != "claude":   # Claude pushes its branch itself, and that writes the upstream here
            own_closed.append(os.path.join(common, "config"))
        if gitdir != common:
            own_closed.append(os.path.join(common, "worktrees"))

    def deny(paths):
        return f'(deny file-write* {_paths(paths)} (with message "{tag}"))'
    lines = ["(version 1)", "(allow default)", deny(["/"]), f'(allow file-write* (subpath "/dev") {_paths(opened)})']
    if seat == "claude":
        lines.append(f'(allow file-write* (regex #"^{re.escape(home)}/\\.claude\\.json"))')
    lines += [deny(closed), f"(allow file-write* {_paths(own)})"]
    if own_closed:
        lines.append(deny(own_closed))
    if gitdir and gitdir != common:
        lines.append(f"(allow file-write* {_paths([gitdir])})")
    return "\n".join(lines + [NO_HELPERS])


def already_closed(home=None):
    """True when a box around this process already refuses a write in the home folder: a build whose own
    ticket is about fleet-run.sh runs these programs inside its box, and a second one does not start there.
    Asked of the kernel, because an environment variable could say it without a box. And asked about the home
    folder itself: for a path that does not exist the kernel says "refused" also without any box, and the
    first draft of this file started its probes unboxed for that reason (2026-12-24)."""
    if sys.platform != "darwin":
        return False
    ask = ctypes.CDLL("/usr/lib/libsandbox.1.dylib").sandbox_check
    ask.argtypes, ask.restype = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int], ctypes.c_int
    home = os.path.realpath(home or os.path.expanduser("~"))
    return ask(os.getpid(), None, 0) == 1 and \
        ask(os.getpid(), b"file-write-data", 1 | 0x40000000, ctypes.c_char_p(home.encode())) == 1


def wrap(tree, seat, tag):
    """The words to put before the command. None when closed already, and none off the Mac: no fleet build
    runs there, and GitHub's machines have no such sandbox."""
    if sys.platform != "darwin" or already_closed():
        return []
    head = [os.environ.get("KIPI_SANDBOX_BIN", "/usr/bin/sandbox-exec"), "-p", profile(tree, seat, tag)]
    try:
        p = subprocess.run(head + ["/usr/bin/true"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"the box does not start: {exc}") from exc
    if p.returncode != 0:
        raise ValueError(f"the box does not start: {(p.stderr or p.stdout).strip()[:200]}")
    return head


# In the prompt, because a program that reads "Operation not permitted" without it tries another way.
NOTE = ("WHERE YOU CAN WRITE: this build is closed. It can write in its own work tree, the temp folders and the tool "
        "caches. The Mac refuses every other write with \"Operation not permitted\", whatever tool or script tries it. That "
        "refusal is final: do not try another way. A test that is red because of a file outside your work tree is not "
        "yours to repair: leave it red and name the file in your last message.")

REFUSED = re.compile(r"Sandbox: (\S+?)\(\d+\) deny\(\d+\) file-write\S* (.+)$")


def watch(tag, out):
    """The kernel's own words, one line per program and path, taken while they come: `log show` needs 50 s
    for half an hour (measured 2026-12-24)."""
    p = subprocess.Popen(["/usr/bin/log", "stream", "--style", "compact", "--predicate",
                          f'sender == "Sandbox" AND eventMessage CONTAINS "{tag}"'],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace")
    signal.signal(signal.SIGTERM, lambda *_: (p.kill(), os._exit(0)))
    seen = set()
    with open(out, "a", encoding="utf-8") as fh:
        for line in p.stdout:
            m = REFUSED.search(line.rstrip("\n"))
            if m and m.groups() not in seen:
                seen.add(m.groups())
                fh.write(f"BOX REFUSED a write outside the build's tree: {m[1]} -> {m[2]}\n")
                fh.flush()
    return 0


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("verb", choices=("run", "check", "watch", "note"))
    ap.add_argument("--tree")
    ap.add_argument("--seat", choices=sorted(SEAT_WRITES))
    ap.add_argument("--tag", default="kipi-build")
    ap.add_argument("--out")
    cut = argv.index("--") if "--" in argv else len(argv)
    a, cmd = ap.parse_args(argv[:cut]), argv[cut + 1:]
    if not re.fullmatch(r"[A-Za-z0-9._-]+", a.tag):
        ap.error("--tag takes letters, digits, dot, dash")
    if a.verb == "note":
        print(NOTE)
        return 0
    if a.verb == "watch":
        return watch(a.tag, a.out) if sys.platform == "darwin" and not already_closed() else 0
    if not a.tree or not os.path.isdir(a.tree) or not a.seat or (a.verb == "run" and not cmd):
        ap.error("needs --tree <folder>, --seat and, for run, a command after --")
    try:
        head = wrap(a.tree, a.seat, a.tag)
    except (ValueError, OSError) as exc:
        print(f"build_box: no build without the box: {exc}", file=sys.stderr)
        return EXIT_NO_BOX
    if a.verb == "check":
        return 0
    os.execvp((head + cmd)[0], head + cmd)   # exec: the worker's kill reaches the same process group


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
