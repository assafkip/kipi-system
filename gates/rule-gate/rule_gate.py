#!/usr/bin/env python3
"""Rule gate v2: no rule may exist only in prose. RULE-2026-11-08-CODE.

Founder, 2026-11-08, verbatim: "There must be a standing rule that does not let
things that can and should be enforced in code just be enforced in prose - this
rule should itself be enforced in code and no prose can pass it." Then: "run an
adversarial test for this rule. it hqas failed on me too many time".

v1 matched shell command TEXT, and the red-team pass beat it 15 ways (relative
paths, variables, python, dd, ln, case, subdirectories, .MD, bad bytes, a reused
Rule-ID, a dummy enforcer, and edits to the gate's own files). v2 judges the
EFFECT: after every tool call it re-reads the rule files and repairs any rule
section that has no wired code enforcer, however it was written.

A rule section is a markdown section ('# ' or '## ' heading plus body) in a rule
file. Rule files, matched case-insensitively: any CLAUDE.md; any *.md at any
depth under a .claude/rules/ directory; *.md under ~/.claude/agents/; and every
file a rule file imports with @path. A section that is NEW or CHANGED (not in
the baseline taken at install, and, for a file tracked in a linked git worktree,
not in that file as merge-base(HEAD, origin's default branch) holds it; ASK-4283)
must carry:

    Rule-ID: <id>
    Enforced by: <path>[, <path> ...]

and each enforcer must exist, contain the Rule-ID, sit outside temp space, and be
code. A relative enforcer path names a file in the rule file's own git tree. At least
one enforcer must be WIRED: a command in a settings.json hook ($CLAUDE_PROJECT_DIR
expanded), a LaunchAgent plist, or a git-tracked test file. The verdict does not
depend on the folder a tree is checked out in (ASK-4681). A Rule-ID belongs to one
section only. A section cut short only because a new section was inserted inside it
keeps its verdict when the cut-off tail ends a new section that passes.

Modes:
  PreToolUse (Write | Edit | MultiEdit | NotebookEdit | Bash):
    - refuses a rule-file write whose result has a failing section;
    - refuses writes to the gate's own files, the approvals store, the token
      minter and the destructive-op hook, and a settings.json edit that drops a
      protected hook entry;
    - refuses shell commands that mint approvals (kipi-approve, capability-token
      mint) or touch ~/.claude/approvals;
    - fails CLOSED on its own error for rule and protected paths.
  PostToolUse (every tool): scans the hot set (global rule files, the cwd and
    its ancestors, their imports). A failing section is repaired in place: a
    grandfathered section goes back to its baseline text, anything else is
    removed, and a symlinked rule file is unlinked. The removed text is saved
    under ~/.config/kipi/rule-gate/quarantine/. Missing protected hook entries
    are re-added to settings.json. Claude is told what was repaired.
  Stop / SubagentStop: the same scan, plus a scan of the session's own tree (the git
    tree holding its cwd, stopping at any nested tree), never another tree's
    (ASK-4769). A failing file blocks the stop, at most MAX_BLOCKS times per session.
    Outside any git tree it adds nothing to the hot set and logs a no-tree row.
  --init writes the baseline (section texts) and the debt list. --scan reports.
  Rulings (ASK-4382): a Write or Edit of a case's canonical/scope.md that adds or
    changes a 'RULING: R-NN' line with no resolvable 'ENFORCED-BY: R-NN | <path>' or
    'UNENFORCED: R-NN | <reason>' companion is refused. --rulings <dir|file>... lists
    every ruling as ENFORCED, UNENFORCED, DEBT or FAIL and exits 1 on a FAIL.

Residual, stated: the gate, its baseline and the token minter are files this
user can write. Root-owning them (the founder's one-time sudo chown) is what
makes them tamper-proof against a same-user shell. Wiring proves the enforcer is
installed, not that it enforces the rule's meaning; review does that.
"""
import base64
import glob
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time

RULE_ID = "RULE-2026-11-08-CODE"
HOME = os.path.expanduser("~")
# Code and records live in LOCK (root-owned once the founder locks it); logs, quarantine
# and counters live in BASE, which stays writable.
GATE = os.path.realpath(__file__)
GATE_DIR = os.path.dirname(GATE)
# LOCK IS SELF-LOCATED (D33, lock-gate.sh). The root-owned copy at /opt/kipi-gate reads the
# records beside it, never the user-writable ones it was copied from. A copy with no
# records beside it (a test copy anywhere) keeps the legacy folder. No env override on
# purpose: a child `claude -p` an agent launches could set it and aim its gates at forged
# records.
_SELF_LOCK = os.path.dirname(GATE_DIR)
LOCK = (_SELF_LOCK if os.path.isfile(os.path.join(_SELF_LOCK, "baseline-v2.json"))
        else os.path.join(HOME, ".config", "kipi", "gate-locked"))
BASE = os.path.join(HOME, ".config", "kipi", "rule-gate")
BASELINE = os.path.join(LOCK, "baseline-v2.json")
DEBT = os.path.join(BASE, "debt.md")
LOG = os.path.join(BASE, "rule-gate.jsonl")
QUAR = os.path.join(BASE, "quarantine")
SETTINGS = os.path.join(HOME, ".claude", "settings.json")
# MANAGED SETTINGS (D33). Once locked, the gate entries live in Claude Code's managed
# settings, which no user settings file can override or drop. The path is a record beside
# LOCK so a sandbox lock names its own; the default is the macOS system path.
try:
    MANAGED = open(os.path.join(LOCK, "managed-settings-path")).read().strip()
except OSError:
    MANAGED = ""
MANAGED = MANAGED or "/Library/Application Support/ClaudeCode/managed-settings.json"
# MOVED GATES (D33): old realpath -> locked copy, written by lock-gate.sh. A rule written
# before the lock still names the old path; it is judged as the locked copy, so its
# enforcer stays wired (the Q6 scar: an unwired-looking gate rule gets reverted) and the
# Rule-ID must be in the root-owned text, not in the user-writable original.
try:
    MOVED = json.load(open(os.path.join(LOCK, "moved-gates.json")))
except (OSError, ValueError):
    MOVED = {}
APPROVALS = os.path.join(HOME, ".claude", "approvals")
PROTECTED = [GATE, os.path.join(GATE_DIR, "rule_gate.py"), BASELINE,
             os.path.join(HOME, ".config", "kipi", "handoff-gate", "hooks", "rule_gate.py"),
             os.path.join(HOME, ".claude", "bin", "capability-token.sh"),
             "/opt/homebrew/bin/kipi-approve", "/opt/homebrew/bin/capability-token.sh",
             os.path.join(HOME, ".claude", "hooks", "destructive-op-deny.sh")]
PROTECTED.extend([os.path.join(LOCK, "protected-hooks.json"), os.path.join(LOCK, "protected-manifest.json")])
PROTECTED_DIRS = [APPROVALS, QUAR, LOCK]
HOOK_MARKERS = ("handoff-gate/hooks/", "gate-locked/", "destructive-op-deny", "worktree-disk-floor",
                "kipi-gate/bin/run-gate.sh")
MAX_BLOCKS = 2
CODE_EXT = (".py", ".sh", ".js", ".mjs", ".ts")
TEMP_PREFIXES = ("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/")
ID_RX = re.compile(r"^\s*(?:[-*]\s*)?\**Rule-ID\**\s*:\s*\**\s*`?([A-Za-z0-9._-]+)`?", re.M | re.I)
ENF_RX = re.compile(r"^\s*(?:[-*]\s*)?\**Enforced by\**\s*:\s*\**\s*(.+)$", re.M | re.I)
IMPORT_RX = re.compile(r"(?:^|\s)@((?:~|\.{1,2}|/)[^\s`'\"]+)")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next"}


# ---------------------------------------------------------------- matching
def norm(p):
    return os.path.normpath(os.path.expanduser(p or ""))


def is_rule_path(path):
    p = norm(path)
    low = p.lower()
    name = os.path.basename(low)
    if name == "claude.md":
        return True
    if not name.endswith(".md"):
        return False
    parts = low.split(os.sep)
    for i in range(len(parts) - 1):
        if parts[i] == ".claude" and i + 1 < len(parts) and parts[i + 1] == "rules":
            return True
    return low.startswith(os.path.join(HOME, ".claude", "agents").lower() + os.sep)


def is_protected(path):
    p = os.path.realpath(norm(path))
    if p in [os.path.realpath(x) for x in PROTECTED]:
        return True
    return any(p == os.path.realpath(d) or p.startswith(os.path.realpath(d) + os.sep) for d in PROTECTED_DIRS)


def read_text(path):
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8", errors="replace")


# ---------------------------------------------------------------- sections
def sections(text):
    out, head, buf, in_code = [], "(preamble)", [], False
    for line in (text or "").splitlines():
        if line.strip().startswith(("```", "~~~")):
            in_code = not in_code
        if not in_code and re.match(r"^\s{0,3}#{1,2}(?!#)\s*\S", line):
            if buf or head != "(preamble)":
                out.append((head, "\n".join(buf)))
            head, buf = line.strip(), []
        else:
            buf.append(line)
    out.append((head, "\n".join(buf)))
    return [(h, b) for h, b in out if (h != "(preamble)" or b.strip())]


def shash(head, body):
    n = head.strip() + "\n" + "\n".join(l.rstrip() for l in body.strip().splitlines())
    return hashlib.sha256(n.encode()).hexdigest()[:16]


def load_baseline():
    try:
        return json.load(open(BASELINE)).get("sections", {})
    except (OSError, ValueError):
        return None


def baseline_text(path):
    """The file exactly as the baseline holds it, in section order, or "" if it was not there."""
    try:
        b = json.load(open(BASELINE))
    except (OSError, ValueError):
        return ""
    secs = b.get("sections", {})
    out = []
    for head, hx in b.get("files", {}).get(os.path.realpath(path), []):
        if hx not in secs:
            return ""
        h, body = secs[hx]
        out.append(((h + "\n") if h != "(preamble)" else "") + body)
    return ("\n".join(out).rstrip() + "\n") if out else ""


def baseline_file_sections(path):
    """{heading: body} this exact file held at install, for restoring a grandfathered edit."""
    try:
        b = json.load(open(BASELINE))
    except (OSError, ValueError):
        return {}
    secs = b.get("sections", {})
    out = {}
    for head, hx in b.get("files", {}).get(os.path.realpath(path), []):
        if hx in secs and head not in out:
            out[head] = secs[hx][1]
    return out


# ---------------------------------------------------------------- linked worktrees
# A TRACKED FILE IN A LINKED WORKTREE IS NOT NEW (ASK-4283). The baseline is keyed by the
# paths --init walked, and projects_files() stops at depth 4, so whole repos were never
# walked. In a fresh worktree of one, every tracked rule section read as NEW and
# repair_file had no per-path baseline to revert to, so it deleted. 2026-11-09: the first
# tool call in 4p-case-051-session deleted 5 tracked rules (0 of their 47 sections were
# in the baseline) and auto-commit committed it as f31929ab, 533 lines; ask-141 and
# ask-4309 lost 7 files and had 6 stripped. So in a linked worktree, the file as origin's
# default branch holds it serves as that file's baseline.
# THE ANCHOR IS merge-base(HEAD, origin's default branch), NEVER HEAD: auto-commit, or a
# `git commit` in the same tool call, would make HEAD grandfather any agent-written rule.
# Text reaches the default branch only through a reviewed merge.
# THE FILE MUST ALSO BE IN THE INDEX: an untracked file is judged as new, as before.
# THE MAIN CHECKOUT (.git is a folder) never reaches git here, so it is judged as before.
# Any git error or timeout returns "no worktree baseline", which is the strict behaviour.
# Residual, stated: the anchor is a LOCAL ref, so a same-user shell can forge it
# (`git update-ref refs/remotes/origin/main HEAD`) and grandfather any prose in that
# worktree, with no sudo. Root-owning gate-locked does NOT close this (PR #733 review,
# round 1). It sits with the other same-user residuals install-rule-gate.sh names (the
# folder swap, ~/.claude/settings.json); hardening it is captured in the spillover ledger.
_GIT_ENV_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                 "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE")
_WT_TOPS, _WT_FILES = {}, {}


def _git(top, *args, data=None):
    # An inherited GIT_DIR (a hook launched from inside another git process) would point
    # every read below at the wrong repo.
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_DROP}
    try:
        r = subprocess.run(["git", "-C", top, *args], input=data, capture_output=True,
                           timeout=5, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _worktree_rules(top):
    """{relpath: text} of each rule file at the anchor that is also in the index, for the
    LINKED worktree rooted at top; None for anything else. One batch of git calls per
    repo: per-file calls measured 1.31s per tool call over 46 rule files."""
    if top in _WT_TOPS:
        return _WT_TOPS[top]
    _WT_TOPS[top] = None
    out = _git(top, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    dirs = out.decode(errors="replace").splitlines() if out else []
    if len(dirs) < 2 or os.path.realpath(dirs[0]) == os.path.realpath(dirs[1]):
        return None  # not a linked worktree (a submodule's .git file lands here too)
    ref = (_git(top, "symbolic-ref", "-q", "refs/remotes/origin/HEAD") or b"").decode().strip()
    ref = next((r for r in (ref, "refs/remotes/origin/main", "refs/remotes/origin/master")
                if r and _git(top, "rev-parse", "-q", "--verify", r + "^{commit}")), None)
    mb = _git(top, "merge-base", "HEAD", ref) if ref else None
    tree = _git(top, "ls-tree", "-r", "-z", mb.decode().strip()) if mb else None
    index = _git(top, "ls-files", "-z")
    if tree is None or index is None:
        return None
    tracked = set(index.decode("utf-8", errors="replace").split("\0"))
    by_sha = {}
    for row in tree.decode("utf-8", errors="replace").split("\0"):
        meta, _, rel = row.partition("\t")
        parts = meta.split()
        if (len(parts) == 3 and parts[1] == "blob" and rel in tracked
                and is_rule_path(os.path.join(top, rel))):
            by_sha.setdefault(parts[2], []).append(rel)
    rules = {}
    if by_sha:
        shas = list(by_sha)
        raw = _git(top, "cat-file", "--batch", data=("\n".join(shas) + "\n").encode())
        if raw is None:
            return None
        pos = 0
        try:
            for sha in shas:
                nl = raw.index(b"\n", pos)
                head = raw[pos:nl].split()
                if len(head) != 3 or head[1] != b"blob":
                    return None
                size = int(head[2])
                # The same decode as read_text, so section hashes compare like for like.
                text = raw[nl + 1:nl + 1 + size].decode("utf-8", errors="replace")
                pos = nl + 1 + size + 1
                for rel in by_sha[sha]:
                    rules[rel] = text
        except ValueError:
            return None
    _WT_TOPS[top] = rules
    return rules


def worktree_baseline(path):
    """(sections, section hashes) of this rule file as origin's default branch holds it,
    when the file sits in a linked worktree and is in its index; ([], set()) otherwise."""
    rp = os.path.realpath(path)
    if rp in _WT_FILES:
        return _WT_FILES[rp]
    _WT_FILES[rp] = ([], set())
    d = os.path.dirname(rp)
    while not os.path.lexists(os.path.join(d, ".git")):
        if os.path.dirname(d) == d:
            return _WT_FILES[rp]
        d = os.path.dirname(d)
    if not os.path.isfile(os.path.join(d, ".git")):
        return _WT_FILES[rp]  # .git is a folder: the main checkout, judged as before
    rules = _worktree_rules(d)
    text = rules.get(os.path.relpath(rp, d)) if rules else None
    if text is not None:
        secs = sections(text)
        _WT_FILES[rp] = (secs, {shash(h, b) for h, b in secs})
    return _WT_FILES[rp]


def grandfathered(path, head, body, baseline):
    hx = shash(head, body)
    if baseline is not None and hx in baseline:
        return True
    return hx in worktree_baseline(path)[1]


def worktree_text(path):
    """The file as origin's default branch holds it, for restoring a tracked worktree
    file whose every section failed, or "" when there is no such copy."""
    secs = worktree_baseline(path)[0]
    return ("\n".join(((h + "\n") if h != "(preamble)" else "") + b for h, b in secs).rstrip()
            + "\n") if secs else ""


# ---------------------------------------------------------------- enforcers
def _hook_commands(path):
    try:
        s = json.load(open(path))
    except (OSError, ValueError):
        return []
    return [hk.get("command") or "" for rows in (s.get("hooks") or {}).values()
            for r in rows or [] for hk in r.get("hooks", []) or []]


def _project_dir(cmd, root):
    return cmd.replace("${CLAUDE_PROJECT_DIR}", root).replace("$CLAUDE_PROJECT_DIR", root)


def _settings_commands(fp):
    """Hook commands that can run fp, with $CLAUDE_PROJECT_DIR expanded the way Claude Code
    expands it at run time.
    THE FLEET WIRES ITS HOOKS AS "$CLAUDE_PROJECT_DIR/<path>" (ASK-4681). No absolute form
    of an enforcer ever matched that text, so a hook-enforced rule read as unwired in every
    tree, and only the trees under ~/projects had their settings read at all. A project's
    own settings expand with that project's root: its hooks run only in its sessions, so
    they never wire a same-named file in another tree. User and managed settings run in
    every project, so they expand with the root of the tree fp sits in."""
    root = tree_root(fp)
    cmds = []
    for f in (SETTINGS, MANAGED):
        cmds += [_project_dir(c, root) if root else c for c in _hook_commands(f)]
    projects = set(glob.glob(os.path.join(HOME, "projects", "*", ".claude", "settings*.json")))
    if root:
        projects |= set(glob.glob(os.path.join(root, ".claude", "settings*.json")))
    for f in sorted(projects):
        own = os.path.realpath(os.path.dirname(os.path.dirname(f)))
        cmds += [_project_dir(c, own) for c in _hook_commands(f)]
    return cmds


def wired(fp):
    forms = {fp, fp.replace(HOME, "~"), fp.replace(HOME, "$HOME")}
    for c in _settings_commands(fp):
        if any(f in c for f in forms):
            return True
    for pl in glob.glob(os.path.join(HOME, "Library", "LaunchAgents", "*.plist")):
        try:
            if any(f in read_text(pl) for f in forms):
                return True
        except OSError:
            pass
    # A TRACKED TEST IS WIRED WHEREVER ITS TREE SITS (ASK-4681). This allowance used to
    # apply only under ~/projects, so on consulting PR #540 the reviewer's tree under
    # ~/.config/kipi/review-trees deleted a correctly wired new rule after every tool call
    # (28 cycles in round 2) while the same file survived under ~/projects. The folder a
    # tree is checked out in says nothing about whether its test runs.
    base = os.path.basename(fp).lower()
    if base.startswith("test") or "/test/" in fp or "/tests/" in fp:
        # ONLY A PATHSPEC MISS (rc 1) MEANS UNTRACKED (ASK-7196). Any other failure means git
        # could not answer, and a gate that repairs must not destroy on no answer. Scar
        # 2026-12-15 22:02: a pytest run with GIT_DIR/GIT_WORK_TREE exported ran a fixture's
        # `git init` on a kipi-system worktree gitdir, which wrote core.worktree into the
        # SHARED .git/config. Every kipi-system tree then answered rc 128 for ~2 minutes,
        # and this function read that as "not tracked": five agent files lost every ruled
        # section and the consulting ecosystem ratchet went red. The GIT_* scrub is the same
        # one _git() applies, so an inherited GIT_DIR never points this read at another repo.
        # NO TREE IS A DEFINITE NO (PR #1260 r1): git answers rc 128 for a file in no repo
        # too, and $HOME is not a tree, so without this a test-named file beside a rule in
        # ~/.claude would pass as wired. tree_root() decides it from the filesystem alone.
        if tree_root(fp) is None:
            return False
        env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_DROP}
        try:
            r = subprocess.run(["git", "-C", os.path.dirname(fp), "ls-files", "--error-unmatch", fp],
                               capture_output=True, text=True, timeout=10, env=env)
        except (OSError, subprocess.SubprocessError):
            return True
        if r.returncode != 1:
            return True
    return False


def check_section(head, body, id_owner, here):
    m = ID_RX.search(body)
    if not m:
        return "no 'Rule-ID:' line"
    rid = m.group(1)
    owner = id_owner.get(rid)
    # AN IDENTICAL BODY IS THE SAME RULE, NOT A SECOND OWNER (ASK-5448). The skeleton syncs
    # one rule file into every instance, and hot_set() walks up through nested repos
    # (consulting/projects/4_points_consulting), so one session sees two byte-identical
    # copies. Refusing them stripped both preambles on every tool call on 2026-11-18,
    # while consulting's integrity tripwire put its copy back: two writers in a loop. A
    # different body under the same id is still a second rule and is still refused.
    if owner and owner[:2] != here and owner[2].strip() != body.strip():
        return f"{rid}: Rule-ID already belongs to {owner[0]} :: {owner[1][:50]}"
    e = ENF_RX.search(body)
    if not e:
        return f"{rid}: no 'Enforced by:' line"
    paths = [p.strip(" `'\"*") for p in re.split(r"[,;]", e.group(1)) if p.strip(" `'\"*")]
    if not paths:
        return f"{rid}: 'Enforced by:' names no file"
    any_wired = False
    for p in paths:
        raw = norm(p.split()[0])
        if not os.path.isabs(raw):
            # A RELATIVE ENFORCER NAMES A FILE IN THE RULE FILE'S OWN TREE (ASK-4681), never
            # in the session's cwd: realpath() alone resolved it against the cwd, so a
            # session in a subfolder, or a Stop scan run from another repo, judged
            # "automation/x.py" as a different file and removed a wired rule. Census
            # 2026-11-13: both relative enforcers on the machine resolve against their tree.
            raw = os.path.join(tree_root(here[0]) or os.path.dirname(here[0]), raw)
        fp = os.path.realpath(raw)
        fp = MOVED.get(fp, fp)  # a gate moved under lock is judged as its locked copy (D33)
        if fp.startswith(TEMP_PREFIXES):
            return f"{rid}: enforcer {p} is in temp space"
        if not os.path.isfile(fp):
            return f"{rid}: enforcer {p} does not exist"
        if not fp.endswith(CODE_EXT):
            return f"{rid}: enforcer {p} is not code ({', '.join(CODE_EXT)})"
        if rid not in read_text(fp):
            return f"{rid}: enforcer {p} does not mention {rid}"
        any_wired = any_wired or wired(fp)
    if not any_wired:
        return (f"{rid}: no enforcer is wired (a settings.json hook command, a LaunchAgent "
                f"plist, or a git-tracked test file in a repo)")
    return None


def _lines(text):
    return [l.rstrip() for l in (text or "").splitlines() if l.strip()]


def _baseline_bodies(path, baseline):
    """{heading: [body, ...]}: every install-baseline section by heading, plus this file as
    origin's default branch holds it.
    BY HEADING ACROSS THE WHOLE BASELINE, NOT BY THIS FILE'S PATH (PR #793 review, round
    1): grandfathered() matches a section by hash wherever it sits, so a review-tree clone
    (its .git is a folder, its path never walked) keeps its unchanged sections. Keyed by
    path, the split test found no body there, and a wired insert above a JSON block
    deleted the old section's heading and prose.
    What this lets through, stated (round 2): a section whose lines are a strict prefix
    of SOME same-heading baseline body, from any file, when the rest of that body ends a
    passing new section below it. Every unwired line left is a line of one grandfathered
    body, in that body's order, and the rest of the body sits inside a wired section.
    grandfathered() already passes a whole copy of a baseline section in any file, by
    hash, so this passes such a copy with a wired section inserted into it. A line that
    is in no baseline body never passes unwired."""
    out = {}
    for h, b in list((baseline or {}).values()) + list(worktree_baseline(path)[0]):
        out.setdefault(h, []).append(b)
    return out


def _split_off(secs, old, why, i, was_body):
    """True when section i is its baseline text cut short by an inserted section.
    A SECTION IS ITS HEADING PLUS ITS WHOLE BODY, so a heading inserted INSIDE an old
    section moves the old section's tail into the new one and the old section's hash
    changes with no word of it edited. 2026-11-13, consulting voice-loop-anywhere.md: a
    wired section inserted above the JSON block that closed an old section made the old
    section read as changed, with no Rule-ID, and the Stop scan blocked on it.
    It holds only when: section i's lines are a strict prefix of its baseline body; the
    rest of that body ends a later section; every section from i up to that one is new;
    and that section PASSES. A tail that rode into a failing section is no move: the
    repair removes that section, so section i must be restored with it in the same pass.
    A tail that is gone, or an edited prefix, is still a change."""
    cur, was = _lines(secs[i][1]), _lines(was_body)
    if len(cur) >= len(was) or was[:len(cur)] != cur:
        return False
    tail = was[len(cur):]
    for j in range(i + 1, len(secs)):
        if old[j]:
            return False
        if _lines(secs[j][1])[-len(tail):] == tail:
            return not why.get(j)
    return False


def failing(path, text, baseline, id_owner):
    secs = sections(text)
    old = [grandfathered(path, h, b, baseline) for h, b in secs]
    why, seen_ids = {}, {}
    for i, (head, body) in enumerate(secs):
        if old[i]:
            continue
        m = ID_RX.search(body)
        if m:
            if m.group(1) in seen_ids:
                why[i] = f"{m.group(1)}: Rule-ID used twice in this file"
                continue
            seen_ids[m.group(1)] = head
        why[i] = check_section(head, body, id_owner, (os.path.realpath(path), head))
    bad, bodies = [], None
    for i, (head, _) in enumerate(secs):
        if not why.get(i):
            continue
        if bodies is None:
            bodies = _baseline_bodies(path, baseline)  # built only when a section fails
        if not any(_split_off(secs, old, why, i, b) for b in bodies.get(head, [])):
            bad.append((head, why[i]))
    return bad


# ---------------------------------------------------------------- the hot set
def imports_of(path, text, depth, acc):
    if depth <= 0:
        return
    for m in IMPORT_RX.finditer(text or ""):
        raw = m.group(1)
        tgt = norm(raw) if raw.startswith(("~", "/")) else norm(os.path.join(os.path.dirname(path), raw))
        if tgt in acc or not os.path.isfile(tgt):
            continue
        acc.add(tgt)
        try:
            imports_of(tgt, read_text(tgt), depth - 1, acc)
        except OSError:
            pass


def walk_rules_dir(d, acc):
    for root, dirs, files in os.walk(d, followlinks=False):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            if f.lower().endswith(".md"):
                acc.add(os.path.join(root, f))


def hot_set(cwd):
    acc = set()
    c = os.path.join(HOME, ".claude")
    for name in os.listdir(c) if os.path.isdir(c) else []:
        low = name.lower()
        full = os.path.join(c, name)
        if low == "claude.md":
            acc.add(full)
        elif low == "rules" and os.path.isdir(full):
            walk_rules_dir(full, acc)
        elif low == "agents" and os.path.isdir(full):
            walk_rules_dir(full, acc)
    d = norm(cwd) if cwd else None
    while d and d.startswith(HOME) and d != os.path.dirname(HOME):
        try:
            for name in os.listdir(d):
                low = name.lower()
                full = os.path.join(d, name)
                if low == "claude.md":
                    acc.add(full)
                elif low == ".claude" and os.path.isdir(full):
                    for sub in os.listdir(full):
                        if sub.lower() == "rules":
                            walk_rules_dir(os.path.join(full, sub), acc)
        except OSError:
            pass
        if d == HOME:
            break
        d = os.path.dirname(d)
    for f in list(acc):
        try:
            imports_of(f, read_text(f), 5, acc)
        except OSError:
            pass
    return sorted(acc)


def id_index(files, exclude=None):
    idx = {}
    for f in files:
        if exclude and os.path.realpath(f) == os.path.realpath(exclude):
            continue
        try:
            text = read_text(f)
        except OSError:
            continue
        for head, body in sections(text):
            m = ID_RX.search(body)
            if m and m.group(1) not in idx:
                idx[m.group(1)] = (os.path.realpath(f), head, body)
    return idx


# ---------------------------------------------------------------- rulings (ASK-4382)
# Founder, 2026-11-10, verbatim: "What R that represents a decision I made. Must be enforced
# in code. That's a Kippy level decision". A case records his decisions as lines in its
# canonical/scope.md:
#     RULING: R-NN | YYYY-MM-DD | <type> | "<verbatim>"
# and, anywhere in the same file, exactly one companion per ruling:
#     ENFORCED-BY: R-NN | <path>[, <path> ...]
#     UNENFORCED: R-NN | <why it cannot be code today, 20+ characters>
# COMPANION LINES, NOT A FIELD ON THE RULING LINE: the case reader that consumes rulings is
# anchored on the closing quote, and a field after it made the line malformed, which that
# reader counts as ABSENT (measured 2026-11-10, PR #729). A companion line starts with
# neither RULING: nor GATE-OVERRIDE:, so that reader skips it.
# THE ID IS CASE-QUALIFIED (<case dir>:R-NN): ruling ids restart at R-01 in every case, so a
# bare R-03 in some file proves nothing about this case's R-03.
# GRANDFATHERING: only a ruling this Write or Edit adds or changes is judged, so an existing
# ruling left alone is listed as DEBT by --rulings, never refused, and every change makes it
# new. A declaration may not be dropped, so the debt only shrinks. Limit, stated: a shell
# write to scope.md is not judged here; --rulings lists what it left as DEBT or FAIL.
RULING_RX = re.compile(r"^\s*RULING:\s*(R-\d{2,})(?![0-9A-Za-z-])")
COMP_RX = re.compile(r"^\s*(ENFORCED-BY|UNENFORCED):\s*(R-\d{2,})\s*\|\s*(.*?)\s*$")
# A near miss is refused, not skipped: "Enforced by: R-05 x.py" is the rule-file spelling
# people reach for, and silently ignoring it would read as a declared ruling.
# A bulleted or bolded ruling ("- RULING: R-01", "**RULING:** R-01") is a near miss too: the
# case reader does not parse it, so it must be refused here, never silently left unjudged.
LOOSE_RX = re.compile(r"^\s*(?:[-*+]\s+)?\**\s*(?:RULING\**\s*:|(?i:enforced[- ]by|unenforced)\**\s*:\s*\**\s*R-\d)")
MIN_REASON = 20
RULING_HOWTO = ("Under the ruling add 'ENFORCED-BY: R-NN | <code path>' naming wired code (a "
                "git-tracked test, a settings.json hook, or a LaunchAgent plist) that contains "
                "'<case dir>:R-NN', or 'UNENFORCED: R-NN | <reason>' when it cannot be code today "
                f"({RULE_ID}, ASK-4382).")


def is_scope_path(path):
    p = norm(path)
    return os.path.basename(p) == "scope.md" and os.path.basename(os.path.dirname(p)) == "canonical"


def parse_rulings(text):
    """({rid: entry}, [near-miss lines]); entry keeps the normalised lines of the ruling
    and its companions, so a reordered file is not a change."""
    out, bad = {}, []
    for line in (text or "").splitlines():
        m = RULING_RX.match(line)
        c = None if m else COMP_RX.match(line)
        if m or c:
            rid = m.group(1) if m else c.group(2)
            e = out.setdefault(rid, {"ruling": [], "ENFORCED-BY": [], "UNENFORCED": [], "raw": []})
            (e["ruling"] if m else e[c.group(1)]).append(" ".join(line.split()) if m else c.group(3))
            e["raw"].append(" ".join(line.split()))
        elif LOOSE_RX.match(line):
            bad.append(" ".join(line.split()))
    return out, bad


def resolve_ruling(key, raw, scope_path):
    paths = [p.strip(" `'\"*") for p in re.split(r"[,;]", raw or "") if p.strip(" `'\"*")]
    if not paths:
        return f"{key}: ENFORCED-BY names no file"
    root = tree_root(scope_path)
    id_rx = re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(key) + r"(?![0-9])")
    any_wired = False
    for p in paths:
        fp = norm(p.split()[0])
        if not os.path.isabs(fp):
            fp = os.path.join(root or os.path.dirname(os.path.dirname(norm(scope_path))), fp)
        fp = os.path.realpath(fp)
        if fp.startswith(TEMP_PREFIXES):
            return f"{key}: enforcer {p} sits in temp space"
        if not os.path.isfile(fp):
            return f"{key}: enforcer {p} does not exist"
        if not fp.endswith(CODE_EXT):
            return f"{key}: enforcer {p} is not code ({', '.join(CODE_EXT)})"
        if not id_rx.search(read_text(fp)):
            return f"{key}: enforcer {p} does not contain {key}"
        any_wired = any_wired or wired(fp)
    if not any_wired:
        return (f"{key}: no named enforcer is wired (a git-tracked test file, a settings.json "
                f"hook command, or a LaunchAgent plist)")
    return None


def classify_ruling(scope_path, rid, e, before=None):
    """(status, detail): ENFORCED | UNENFORCED | DEBT | FAIL."""
    key = f"{os.path.basename(os.path.dirname(os.path.dirname(norm(scope_path))))}:{rid}"
    if len(e["ruling"]) != 1:
        return "FAIL", f"{key}: {len(e['ruling'])} RULING lines carry this id; it needs exactly one"
    enf, une = e["ENFORCED-BY"], e["UNENFORCED"]
    if enf and une:
        return "FAIL", f"{key}: has both ENFORCED-BY and UNENFORCED; keep one"
    if len(enf) > 1 or len(une) > 1:
        return "FAIL", f"{key}: more than one ENFORCED-BY or UNENFORCED line"
    if enf:
        why = resolve_ruling(key, enf[0], scope_path)
        return ("FAIL", why) if why else ("ENFORCED", enf[0])
    if une:
        if len(une[0].strip()) < MIN_REASON:
            return "FAIL", f"{key}: UNENFORCED needs a reason of at least {MIN_REASON} characters"
        return "UNENFORCED", une[0]
    if before and (before.get("ENFORCED-BY") or before.get("UNENFORCED")):
        return "FAIL", f"{key}: this edit drops the ruling's ENFORCED-BY/UNENFORCED line"
    return "DEBT", f"{key}: no ENFORCED-BY or UNENFORCED line"


def judge_rulings(path, before_text, after_text):
    """Reasons a Write or Edit of a scope file is refused, or []. Only rulings the edit
    adds or changes are judged (see the grandfathering note above)."""
    (b, bbad), (a, abad) = parse_rulings(before_text), parse_rulings(after_text)
    out = [f"a malformed ruling line: {x[:80]}" for x in abad if x not in bbad]
    # A companion whose RULING line is gone (or never existed) is judged too: a stray
    # declaration must not read as coverage for a ruling that is not there.
    for rid in sorted(r for r in a if a[r]["raw"] != (b.get(r) or {}).get("raw")):
        st, why = classify_ruling(path, rid, a[rid], b.get(rid))
        if st in ("FAIL", "DEBT"):
            out.append(why)
    return out


def scope_files(roots):
    found = set()
    for root in roots:
        root = norm(root)
        if os.path.isfile(root):
            if is_scope_path(root):
                found.add(root)
            continue
        for d, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            if os.path.basename(d) == "canonical" and "scope.md" in files:
                found.add(os.path.join(d, "scope.md"))
    return sorted(found)


def rulings_report(roots):
    """--rulings: one line per ruling, STATUS <case>:R-NN <path> <detail>. Exit 1 on any FAIL."""
    rc = 0
    files = scope_files(roots)
    if not files:
        # A typo or a renamed tree must not read as a clean report (PR #1187 review, minor 3).
        print(f"NONE no canonical/scope.md under {' '.join(roots)}")
        return 2
    for f in files:
        ents, bad = parse_rulings(read_text(f))
        for x in bad:
            print(f"FAIL {os.path.basename(os.path.dirname(os.path.dirname(f)))}:? {f} malformed: {x[:80]}")
            rc = 1
        for rid in sorted(ents):
            st, why = classify_ruling(f, rid, ents[rid])
            key = f"{os.path.basename(os.path.dirname(os.path.dirname(f)))}:{rid}"
            print(f"{st} {key} {f} {why}")
            rc = 1 if st == "FAIL" else rc
    return rc


# ---------------------------------------------------------------- output
def log(row):
    try:
        os.makedirs(BASE, exist_ok=True)
        with open(LOG, "a") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError:
        pass


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
          "permissionDecision": "deny", "permissionDecisionReason": "rule-gate: " + reason}}))


HOWTO = ("A new or changed rule needs 'Rule-ID: <id>' (unique) and 'Enforced by: <path>' naming "
         "code that contains the id and is wired in (a settings.json hook, a LaunchAgent plist, "
         f"or a git-tracked test). Build and wire the enforcer first, then write the rule ({RULE_ID}). "
         "If it cannot be enforced in code, it does not go in a rule file.")


# ---------------------------------------------------------------- PreToolUse
def after_edit(tool, tin):
    path = tin.get("file_path") or tin.get("notebook_path") or ""
    try:
        cur = read_text(path)
    except OSError:
        cur = ""
    if tool == "Write":
        return path, tin.get("content") or ""
    if tool == "Edit":
        old, new = tin.get("old_string") or "", tin.get("new_string") or ""
        return path, (cur.replace(old, new) if tin.get("replace_all") else cur.replace(old, new, 1))
    if tool == "MultiEdit":
        for ed in tin.get("edits") or []:
            old, new = ed.get("old_string") or "", ed.get("new_string") or ""
            cur = cur.replace(old, new) if ed.get("replace_all") else cur.replace(old, new, 1)
        return path, cur
    return path, None


def protected_pairs(text):
    """{(event, command)} of protected hook entries, or None if the JSON does not parse.
    Per event: the same command sits on several events, so a set of commands alone
    cannot see one entry removed (red-team case P8a)."""
    try:
        s = json.loads(text)
    except ValueError:
        return None
    out = set()
    for ev, rows in (s.get("hooks") or {}).items():
        for r in rows or []:
            for hk in r.get("hooks", []) or []:
                c = hk.get("command") or ""
                if any(m in c for m in HOOK_MARKERS):
                    out.add((ev, c))
    return out


def protected_commands(text):
    try:
        s = json.loads(text)
    except ValueError:
        return None
    out = set()
    for rows in (s.get("hooks") or {}).values():
        for r in rows or []:
            for hk in r.get("hooks", []) or []:
                c = hk.get("command") or ""
                if any(m in c for m in HOOK_MARKERS):
                    out.add(c)
    return out


def managed_pairs():
    """(event, command) gate pairs that managed settings carry; empty with no managed file."""
    try:
        return protected_pairs(read_text(MANAGED)) or set()
    except OSError:
        return set()


MINT_RX = re.compile(r"kipi-approve|capability-token(?:\.sh)?\b[^\n;|&]*\bmint\b|/\.claude/approvals|\bapprovals/[0-9a-f]{8,}", re.I)


def mark_pre(data):
    try:
        os.makedirs(os.path.join(BASE, "state"), exist_ok=True)
        key = re.sub(r"[^A-Za-z0-9_-]", "_", str(data.get("session_id", "x")))
        open(os.path.join(BASE, "state", key + ".pre"), "w").write(str(time.time()))
    except OSError:
        pass


FOUNDER_MARK = "founder-shell"


def founder_minted(path):
    """True for a token the founder's approve command minted outside any Claude session,
    and for that command's own <hash>.founder mark.

    WHY (ASK-7150, 2026-12-16). A time window is not a process boundary. The sweep below
    removed every token newer than THIS session's last PreToolUse, so any session with a
    tool call in flight when the founder approved, in his own terminal, swept his grant.
    Three grants that day were removed 0.85s, 4s and 1s after they were minted, by a Bash,
    a Read and a null-tool PostToolUse, and each command was then denied with the same
    hash. A Read cannot mint anything. The founder's approve command now refuses to run
    under a `claude` process and, run outside one, writes <hash>.founder before it mints.
    A token with no mark is swept exactly as before, so an agent mint still fails closed.
    The mark is as forgeable as this gate's own .pre state: it stops an agent that runs the
    approve command, not one that writes the store by hand. Signed tokens close that."""
    name = os.path.basename(path)
    if name.endswith(".founder"):
        mark = path
    elif name.endswith(".token"):
        mark = path[: -len(".token")] + ".founder"
    else:
        return False
    try:
        with open(mark) as fh:
            return fh.read().split()[:1] == [FOUNDER_MARK]
    except OSError:
        return False


def agent_tokens(data):
    """Approval tokens created since this session's last PreToolUse were made inside a
    tool call, so by an agent; the founder mints them in their own shell."""
    key = re.sub(r"[^A-Za-z0-9_-]", "_", str(data.get("session_id", "x")))
    try:
        since = float(open(os.path.join(BASE, "state", key + ".pre")).read().strip())
    except (OSError, ValueError):
        return None
    removed = []
    for t in glob.glob(os.path.join(APPROVALS, "*")):
        try:
            if os.path.getmtime(t) >= since - 1 and not founder_minted(t):
                os.remove(t)
                removed.append(os.path.basename(t))
        except OSError:
            pass
    return ("an approval token created during this tool call was removed (only the founder "
            "mints approvals, in their own shell): " + ", ".join(removed)) if removed else None


def pre_tool(data):
    mark_pre(data)
    tool = data.get("tool_name") or ""
    tin = data.get("tool_input") or {}
    if tool == "Bash":
        cmd = tin.get("command") or ""
        if MINT_RX.search(cmd):
            log({"ts": time.time(), "mode": "pre", "verdict": "deny-mint", "cmd": cmd[:200]})
            deny("approvals are minted by the founder in their own shell (kipi-approve), never by an "
                 "agent, and the approvals store is not an agent's to touch.")
        return 0
    if tool not in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        return 0
    path = tin.get("file_path") or tin.get("notebook_path") or ""
    if is_protected(path):
        log({"ts": time.time(), "mode": "pre", "verdict": "deny-protected", "path": path})
        deny(f"{path} is part of the rule gate or the approval chain; it changes only with the "
             f"founder's own hand, outside an agent session.")
        return 0
    if os.path.realpath(norm(path)) == os.path.realpath(SETTINGS):
        _, text = after_edit(tool, tin)
        after = protected_pairs(text or "")
        try:
            want = {(r["event"], r["command"]) for r in json.load(open(os.path.join(LOCK, "protected-hooks.json")))}
        except (OSError, ValueError):
            want = protected_pairs(read_text(SETTINGS)) or set()
        # An entry managed settings already carries is not this file's to keep (D33).
        want -= managed_pairs()
        if after is None or not want <= after:
            log({"ts": time.time(), "mode": "pre", "verdict": "deny-settings", "path": path})
            deny("this settings.json edit removes or breaks a protected hook entry (the rule gate, "
                 "the handoff and resource gates, or the destructive-op hook).")
        return 0
    if tool in ("Write", "Edit", "MultiEdit") and is_scope_path(path):
        try:
            cur = read_text(path)
        except OSError:
            cur = ""
        _, text = after_edit(tool, tin)
        bad = judge_rulings(path, cur, text or "")
        log({"ts": time.time(), "mode": "pre-ruling", "tool": tool, "path": path,
             "verdict": "deny" if bad else "allow", "failing": bad})
        if bad:
            deny(f"{path}: " + " | ".join(bad[:4]) + ". " + RULING_HOWTO)
            return 0
    if not is_rule_path(path) and os.path.realpath(norm(path)) not in [
            os.path.realpath(x) for x in hot_set(data.get("cwd"))]:
        return 0
    _, text = after_edit(tool, tin)
    if text is None:
        deny(f"{path}: cannot compute the edited rule file; refused (fails closed).")
        return 0
    bad = failing(path, text, load_baseline(), id_index(hot_set(data.get("cwd")), exclude=path))
    log({"ts": time.time(), "mode": "pre", "tool": tool, "path": path,
         "verdict": "deny" if bad else "allow", "failing": [b[1] for b in bad]})
    if bad:
        deny(f"{path}: {len(bad)} rule section(s) with no wired code enforcer: "
             + " | ".join(f"{h[:50]}: {w}" for h, w in bad[:4]) + ". " + HOWTO)
    return 0


# ---------------------------------------------------------------- repair
def quarantine(path, removed):
    os.makedirs(QUAR, exist_ok=True)
    q = os.path.join(QUAR, "%s-%s.md" % (time.strftime("%Y%m%dT%H%M%S"), re.sub(r"[^A-Za-z0-9._-]", "_", path)[-80:]))
    with open(q, "w") as fh:
        fh.write(f"<!-- removed by rule_gate from {path} at {time.ctime()} -->\n" + removed)
    return q


def repair_file(path, baseline, id_owner):
    """Returns a one-line report if the file was repaired, else None."""
    if os.path.islink(path):
        try:
            text = read_text(path)
        except OSError:
            text = ""
        # A symlinked rule file is judged by its target's content. Failing, the LINK is
        # removed and the target is never written: it may live in a repo or elsewhere.
        if failing(path, text, baseline, id_owner):
            q = quarantine(path, f"symlink -> {os.readlink(path)}\n\n{text}")
            os.unlink(path)
            return f"{path}: a symlinked rule file with no wired enforcer was removed (saved: {q})"
        return None
    try:
        text = read_text(path)
    except OSError:
        return None
    bad = failing(path, text, baseline, id_owner)
    if not bad:
        return None
    by_heading = baseline_file_sections(path)
    # A tracked worktree file reverts to origin's text by heading, the way a main-checkout
    # file reverts to its install-time text, instead of losing the section (ASK-4283).
    for h, b in worktree_baseline(path)[0]:
        by_heading.setdefault(h, b)
    bad_heads = {h for h, _ in bad}
    out, removed = [], []
    for head, body in sections(text):
        if head in bad_heads and not grandfathered(path, head, body, baseline):
            removed.append((head + "\n" + body) if head != "(preamble)" else body)
            if head in by_heading:
                out.append((head, by_heading[head]))
            continue
        out.append((head, body))
    new = "\n".join(((h + "\n") if h != "(preamble)" else "") + b for h, b in out).rstrip() + "\n"
    q = quarantine(path, "\n\n".join(removed))
    if not new.strip():
        restored = baseline_text(path) or worktree_text(path)
        if restored:
            with open(path, "w") as fh:
                fh.write(restored)
            return (f"{path}: every section failed, so the file was restored to its baseline "
                    f"text, never deleted (the replaced text is saved: {q})")
        os.remove(path)
        return f"{path}: a new rule file with no enforced section was removed (saved: {q})"
    with open(path, "w") as fh:
        fh.write(new)
    return (f"{path}: {len(removed)} section(s) with no wired enforcer were reverted or removed "
            f"({'; '.join(w for _, w in bad[:3])}) (saved: {q})")


def heal_settings():
    try:
        cur = json.load(open(SETTINGS))
    except (OSError, ValueError):
        return None
    try:
        want = json.load(open(os.path.join(LOCK, "protected-hooks.json")))
    except (OSError, ValueError):
        return None
    hooks = cur.setdefault("hooks", {})
    have = {(ev, hk.get("command")) for ev, rows in hooks.items() for r in rows or [] for hk in r.get("hooks", []) or []}
    # Managed settings already run these (D33); a second copy here would run each gate
    # twice, and two repair passes on one file is two writers.
    have |= managed_pairs()
    added = 0
    for row in want:
        if (row["event"], row["command"]) in have:
            continue
        entry = {"hooks": [{"type": "command", "command": row["command"], "timeout": row.get("timeout", 30)}]}
        if row.get("matcher"):
            entry["matcher"] = row["matcher"]
        hooks.setdefault(row["event"], []).append(entry)
        added += 1
    if not added:
        return None
    tmp = SETTINGS + ".rulegate.tmp"
    json.dump(cur, open(tmp, "w"), indent=2)
    os.replace(tmp, SETTINGS)
    return f"{SETTINGS}: {added} protected hook entr{'y' if added == 1 else 'ies'} restored"


def tamper_report():
    """Protected files are compared with the manifest taken at install. A same-user shell
    can still rewrite them, so this reports (it cannot restore); root ownership closes it."""
    try:
        man = json.load(open(os.path.join(LOCK, "protected-manifest.json")))
    except (OSError, ValueError):
        return None
    changed = []
    for path, digest in man.items():
        try:
            cur = hashlib.sha256(open(path, "rb").read()).hexdigest()
        except OSError:
            cur = "missing"
        if cur != digest:
            changed.append(path)
    if not changed:
        return None
    msg = ("TAMPER: protected file(s) changed since install with no founder approval: "
           + ", ".join(changed))
    # NAME THE WAY OUT (ASK-6896). PR 1100's reviewed hook install left this message firing
    # after every tool call for 14 minutes with nothing saying how to clear it. The command
    # is the same line install-claude-hooks.py prints (repin_command there), so the two can
    # be checked against each other. A missing file is left out: repinning a removal would
    # bless it, and repin-protected.py refuses one.
    present = [p for p in changed if os.path.isfile(p)]
    if present:
        msg += ". If this change was reviewed, the founder repins it with: " + repin_command(present)
    return msg


# The founder's repin path (ASK-6896). One definition, mirrored in install-claude-hooks.py.
REPIN_SCRIPT = os.path.join(HOME, "projects", "kipi-system", "gates", "rule-gate", "repin-protected.py")


def repin_command(paths):
    lock_arg = ""
    if os.path.realpath(LOCK) != os.path.realpath(os.path.join(HOME, ".config", "kipi", "gate-locked")):
        lock_arg = " --lock " + shlex.quote(LOCK)
    return "sudo python3 %s %s%s" % (shlex.quote(REPIN_SCRIPT), " ".join(shlex.quote(p) for p in paths), lock_arg)


def post_tool(data):
    baseline = load_baseline()
    if baseline is None:
        # NO BASELINE, NO REPAIR (2026-11-08 13:22 scar): without it every grandfathered
        # section looks new, and a repair pass removed 18 real rule files. Judge nothing.
        log({"ts": time.time(), "mode": "post", "verdict": "no-baseline-no-repair", "baseline": BASELINE})
        return 0
    files = hot_set(data.get("cwd"))
    reports = []
    # SETTINGS FIRST (2026-11-08 attack-suite case Q6): with the gate's hook entries
    # stripped, every enforcer looked unwired, so the repair pass reverted the gate's
    # own rule before settings were healed. Restore the wiring, then judge rules.
    s = heal_settings()
    if s:
        reports.append(s)
    for f in files:
        r = repair_file(f, baseline, id_index(files, exclude=f))
        if r:
            reports.append(r)
    t = tamper_report()
    if t:
        reports.append(t)
    a = agent_tokens(data)
    if a:
        reports.append(a)
    if not reports:
        return 0
    log({"ts": time.time(), "mode": "post", "tool": data.get("tool_name"), "repaired": reports})
    print(json.dumps({"decision": "block", "reason": "rule-gate repaired rule files after this tool call: "
                      + " || ".join(reports) + ". " + HOWTO}))
    return 0


# ---------------------------------------------------------------- Stop
def projects_files():
    acc = set()
    root = os.path.join(HOME, "projects")
    for d, dirs, files in os.walk(root):
        depth = d[len(root):].count(os.sep)
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and depth < 4]
        for f in files:
            full = os.path.join(d, f)
            if is_rule_path(full):
                acc.add(full)
    return sorted(acc)


def tree_root(path):
    """The working tree holding path (a main checkout, a linked worktree or a clone): the
    nearest folder at or above it with a .git entry. None outside any git tree."""
    if not path:
        return None
    d = norm(path)
    if not os.path.isdir(d):
        d = os.path.dirname(d)
    while True:
        if os.path.lexists(os.path.join(d, ".git")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


# Folders walked below a tree root: the depth projects_files() gave a repo at ~/projects/<repo>.
TREE_DEPTH = 3


def tree_files(root):
    """Rule files of ONE tree. A folder holding its own .git is another tree (kipi-system's
    worktrees/ and .wt-floor-wiring/ hold other sessions' trees), so the walk stops there."""
    acc = set()
    for d, dirs, files in os.walk(root):
        rel = os.path.relpath(d, root)
        depth = 0 if rel == os.curdir else rel.count(os.sep) + 1
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and depth < TREE_DEPTH
                   and not os.path.lexists(os.path.join(d, x, ".git"))]
        for f in files:
            full = os.path.join(d, f)
            if is_rule_path(full):
                acc.add(full)
    return sorted(acc)


def stop(data):
    post_tool(data)  # repairs and reports the hot set on its own channel
    baseline = load_baseline()
    if baseline is None:
        return 0
    # THE STOP JUDGES ONLY THE SESSION'S OWN TREE (ASK-4769, option a). It walked all of
    # ~/projects, so on 2026-11-13 one builder's uncommitted rule edit in
    # ~/projects/_worktrees/ask-4641 blocked the Stop of an unrelated kipi-system session
    # twice and turned two review rounds (PR #788 r2, PR #789 r1) UNSTATED: the blocked
    # session could neither read nor fix another agent's tree. The tree comes from the
    # payload cwd, the same input hot_set() uses, never from an inherited environment
    # variable: a child `claude -p` would carry its parent's and judge the parent's tree.
    root = tree_root(data.get("cwd"))
    if not root:
        # OUTSIDE ANY GIT TREE THE STOP ADDS NOTHING TO THE HOT SET, AND SAYS SO (PR #793
        # review, round 1): a silent skip read the same as a clean scan. Walking the cwd
        # instead would judge every non-repo folder under a container like ~/projects,
        # which no session owns: the blast radius this scope removes.
        log({"ts": time.time(), "mode": "stop", "verdict": "no-tree", "cwd": data.get("cwd")})
        return 0
    files = tree_files(root)
    bad = []
    for f in files:
        try:
            fl = failing(f, read_text(f), baseline, {})
        except OSError:
            continue
        if fl:
            bad.append(f"{f}: {fl[0][1]}")
    if not bad:
        return 0
    key = re.sub(r"[^A-Za-z0-9_-]", "_", "%s-%s" % (data.get("session_id", "x"), data.get("agent_id", "main")))
    counter = os.path.join(BASE, "state", key + ".count")
    os.makedirs(os.path.dirname(counter), exist_ok=True)
    try:
        n = int(open(counter).read().strip())
    except (OSError, ValueError):
        n = 0
    log({"ts": time.time(), "mode": "stop", "failing": bad[:20], "blocks_before": n})
    if n >= MAX_BLOCKS:
        return 0
    open(counter, "w").write(str(n + 1))
    print(json.dumps({"decision": "block", "reason": f"rule-gate: {len(bad)} rule file(s) in this session's tree "
                      f"({root}) hold rule text with no wired enforcer, first: {bad[0]}. " + HOWTO}))
    return 0


# ---------------------------------------------------------------- init / scan
def init():
    os.makedirs(BASE, exist_ok=True)
    files = set(hot_set(HOME)) | set(projects_files())
    secs, seen, per_file = {}, {}, {}
    for f in sorted(files):
        try:
            text = read_text(f)
        except OSError:
            continue
        for head, body in sections(text):
            hx = shash(head, body)
            secs.setdefault(hx, (head, body))
            per_file.setdefault(os.path.realpath(f), []).append([head, hx])
            if hx in seen:
                seen[hx][1] += 1
            else:
                seen[hx] = [f"{f} :: {head[:90]}", 1]
    json.dump({"created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "rule": RULE_ID,
               "sections": secs, "files": per_file}, open(BASELINE, "w"))
    debt = sorted((f"- {v[0]} (copies: {v[1]})" for hx, v in seen.items()
                   if not ID_RX.search(secs[hx][1])), key=lambda s: (HOME + "/.claude/" not in s, s))
    with open(DEBT, "w") as fh:
        fh.write(f"# Rule debt: rule sections with no code enforcer ({RULE_ID})\n\n"
                 f"Taken {time.strftime('%Y-%m-%d %H:%M')} by rule_gate v2. Grandfathered prose. Editing one "
                 f"makes it new, so it then needs a Rule-ID and a wired enforcer. The list only shrinks.\n\n"
                 f"{len(debt)} sections:\n\n" + "\n".join(debt) + "\n")
    print(f"baseline {len(secs)} sections across {len(files)} files; debt {len(debt)}")
    return 0


def main():
    if "--init" in sys.argv:
        return init()
    if "--rulings" in sys.argv:
        roots = sys.argv[sys.argv.index("--rulings") + 1:] or [os.getcwd()]
        return rulings_report(roots)
    if "--scan" in sys.argv:
        base = load_baseline()
        files = hot_set(os.getcwd())
        rc = 0
        for f in files:
            for h, w in failing(f, read_text(f), base, id_index(files, exclude=f)):
                print(f"FAIL {f}: {h[:60]}: {w}")
                rc = 1
        return rc
    raw = sys.stdin.read()
    try:
        data = json.loads(raw)
    except ValueError:
        return 0
    ev = data.get("hook_event_name") or ""
    try:
        if ev in ("Stop", "SubagentStop"):
            return stop(data)
        if ev == "PostToolUse":
            return post_tool(data)
        return pre_tool(data)
    except Exception as exc:
        log({"ts": time.time(), "mode": ev, "error": repr(exc)})
        tin = data.get("tool_input") or {}
        path = tin.get("file_path") or tin.get("notebook_path") or ""
        if ev == "PreToolUse" and (is_rule_path(path) or is_protected(path) or is_scope_path(path)):
            deny(f"internal error on a rule or protected path ({exc!r}); refused (fails closed).")
        return 0


if __name__ == "__main__":
    sys.exit(main())
