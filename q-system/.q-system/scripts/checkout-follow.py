#!/usr/bin/env python3
"""Five-minute catch-up: every checkout to its upstream when it moves (ASK-7062 step 5, ASK-7023).

The scar. ~/projects/kipi-system sat 29 commits behind origin/main for two days while
launchd jobs ran their code from it (ASK-7023), and consulting fell behind three more
times in one evening, each right after a merge. Nothing moved a checkout when main moved:
lessons-daily fast-forwarded the skeleton only before a fan-out, and follow_main.sh merged
consulting once a day at 07:50. GitHub cannot push to this laptop, so the trigger is a
short interval, not a webhook.

One tick, per row of checkout-follow.json (the owner of each checkout and why):
  fetch, rev-parse HEAD and the upstream. Equal is the no-op: nothing else runs.
  ff        this script moves it, --ff-only, never a merge. An untracked file where the upstream
            adds one holds only itself.
  merge     this script merges the upstream into local main, which is ahead by design
            (auto-commit state). A dirty or staged file holds only itself, never the merge;
            a committed conflict holds, for SETTLE_S on a row that says so. Never a push,
            rebase or abort.
  delegate  the named owner moves it; this only runs the owner when behind.
  hold      nothing moves it.

A target that cannot move pages ONCE per state change through slack-notify.sh (a Linear
ticket for Sana), says it again every RESAY_S while it lasts, and the state advances only once the page is delivered: advancing first
turned one dropped alert into a silent stall in follow_main.sh (PR 247 review major).

Exit 0 always after a tick it could read; 2 when the policy or registry cannot be read
(then nothing was measured, and saying 0 would be a lie).
"""
from __future__ import annotations

import argparse
import functools
import glob
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
TREE = HERE.parents[2]  # the tree this copy runs from (a pinned worktree under launchd).
# parents[1] was q-system/, so the fallback registry path never existed (PR #1192 review minor 1).
POLICY = Path(os.environ.get("KIPI_CHECKOUT_FOLLOW_POLICY", HERE.parent / "checkout-follow.json"))
STATE_DIR = Path(os.environ.get("KIPI_CHECKOUT_FOLLOW_STATE",
                                Path.home() / ".local/state/kipi/checkout-follow"))
NOTIFY = os.environ.get("KIPI_NOTIFY", str(HERE / "slack-notify.sh"))
FETCH_S = int(os.environ.get("KIPI_CHECKOUT_FOLLOW_FETCH_S", "120"))
DELEGATE_S = int(os.environ.get("KIPI_CHECKOUT_FOLLOW_DELEGATE_S", "900"))
DELEGATE_RETRY_S = int(os.environ.get("KIPI_CHECKOUT_FOLLOW_DELEGATE_RETRY_S", "3600"))
# A held state is reported again this often, with the same text, for as long as it lasts.
# THE SCAR (ASK-7575). This script paged once per state. linear-alert-triage.py's quiet rule
# (ASK-7845) closes a held alert that nothing counted for 24h, as a condition that stopped.
# So consulting's checkout stayed held for a week while its tickets were closed as recovered.
# alert-to-linear counts a repeat on the open ticket, so this adds no second ticket. It has to
# stay under that rule's QUIET_HOURS, which the test compares.
RESAY_S = 20 * 3600
# A run that stays busy this long is stuck, not busy: it pages (once).
BUSY_PAGE_S = int(os.environ.get("KIPI_CHECKOUT_FOLLOW_BUSY_PAGE_S", "3600"))
# On a row with `"conflicts": "settle"`, a committed conflict nobody resolved in this time is
# settled HERE, by this script, with the upstream's file. On every merge row, a file kept back
# this long is paged with the PR that would end it (ASK-7953).
SETTLE_S = int(os.environ.get("KIPI_CHECKOUT_FOLLOW_SETTLE_S", str(24 * 3600)))
# An instance's own sessions write these (hooks/auto-commit.py commits them on local main), and
# nothing runs them, so on a conflict the local file is the one to keep.
SESSION_DOCS = ("q-system/output/", "q-system/memory/")
MARKER_MAX_AGE_S = int(os.environ.get("KIPI_UPDATE_RUN_MARKER_MAX_AGE_S", "7200"))
# A hook or alias can export these, and they outrank -C (scar: a harness wrote the real repo).
_GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
            "GIT_OBJECT_DIRECTORY")
GIT_OPS = ("MERGE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "index.lock")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg: str) -> None:
    print(f"{now_iso()} {msg}", flush=True)


def _env(extra=None):
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV}
    env.update(extra or {})
    return env


def git(path, *args, timeout=60):
    return subprocess.run(["git", "-C", str(path), *args], env=_env(), capture_output=True,
                          text=True, timeout=timeout)


def expand(s: str, path: str = "") -> str:
    s = s.replace("{path}", path).replace("{uid}", str(os.getuid()))
    return os.path.expanduser(s)


# ---- inputs -------------------------------------------------------------------------

def registry_path() -> Path:
    env = os.environ.get("KIPI_INSTANCE_REGISTRY")
    return Path(env) if env else TREE / "instance-registry.json"


def load_targets(policy: dict, registry: dict) -> tuple[list[dict], list[str]]:
    """(targets, uncovered names). The skeleton and every registry instance must have a row."""
    rows = policy.get("targets", {})
    named = {}
    sk = (registry.get("skeleton") or {}).get("path")
    for name, row in rows.items():
        if row.get("source") == "skeleton":
            named[name] = sk
    for inst in registry.get("instances", []):
        named.setdefault(inst.get("name"), inst.get("path"))
    # The repo is public: client instances are never named in the policy, so they take
    # `default`. Without one, an unnamed instance is uncovered and pages (no-decision).
    default = policy.get("default")
    unnamed = sorted(n for n in named if n and n not in rows)
    uncovered = [] if default else list(unnamed)
    if sk and not any(r.get("source") == "skeleton" for r in rows.values()):
        uncovered.insert(0, "skeleton")
    targets = []
    for name, row in rows.items():
        # A `paths_glob` row covers a FAMILY of checkouts that the registry never names and
        # whose membership changes without a policy edit: ~/projects/_runners/*-main, the
        # detached main runners for client repos parked on a working branch (ASK-7157). One
        # target per match, each with its own page-once state. Zero matches is zero targets,
        # deliberately: the first runners are created after the ASK-7149 K1 client PRs merge,
        # and a row for a directory that does not exist yet must not page `missing`.
        if row.get("paths_glob"):
            for match in sorted(glob.glob(os.path.expanduser(row["paths_glob"]))):
                if os.path.isdir(match):
                    targets.append(dict(row, name=f"{name}-{os.path.basename(match)}",
                                        path=match))
            continue
        path = row.get("path") or named.get(name)
        if not path:
            continue  # a row for an instance no longer in the registry: nothing to follow
        targets.append(dict(row, name=name, path=os.path.expanduser(path)))
    if default:
        for name in unnamed:
            targets.append(dict(default, name=name, path=os.path.expanduser(named[name])))
    return targets, uncovered


# ---- page once ----------------------------------------------------------------------

def _state_file(name: str) -> Path:
    return STATE_DIR / f"{name}.json"


def read_state(name: str) -> dict:
    try:
        return json.loads(_state_file(name).read_text())
    except (OSError, ValueError):
        return {"state": "ok", "since": time.time()}


# Who takes the next step (ASK-7405). "diverged" was counted for weeks and named nobody: on
# 2026-12-23 six checkouts held 560 commits their GitHub branch lacked.
_AGAIN = " This job tries again every 5 minutes."
NEXT_STEP = {
    "conflict": ". Next: a merge by hand under ASK-7405, both versions kept." + _AGAIN,
    "dirty-overlap": ". Next: the named path moves aside by hand under ASK-7405, with a copy." + _AGAIN,
    "diverged": ". Next: a merge by hand under ASK-7405; this row only moves forward." + _AGAIN,
    "refused": ". Next: ASK-7405 reads why git refused." + _AGAIN,
    "rewritten": ". Next: ASK-7405 compares the two histories; nothing is dropped.",
    "unlanded": ". Next: unlanded-work.py (every 2 h, in linear-triage-health.py) reopens the ticket "
                "behind each file, and the worker lands it in kipi-system. Then this job merges by itself.",
}


def outcome(target: dict, state: str, detail: str, key: str = "") -> str:
    """Record `state`; page on a change into a non-ok state, once. Returns the state kept.

    `key` names one page inside a state that can need more than one ("conflict:<which files>").
    Without it, a state already paged that way is the same page again."""
    name = target["name"]
    prev = read_state(name)
    if "Next:" not in detail:
        detail += NEXT_STEP.get(state, "")
    new_page = bool(key) and key not in prev.get("paged", [])
    key = key or next((k for k in reversed(prev.get("paged", [])) if k.startswith(state + ":")), state)
    # busy and busy-stuck are one family: resetting `since` on the flip back to busy paged
    # a stuck job every BUSY_PAGE_S instead of once (self-review before PR, ASK-7062).
    family = lambda s: "busy" if s in ("busy", "busy-stuck") else s  # noqa: E731
    same = family(prev.get("state")) == family(state)
    since = prev.get("since", time.time()) if same else time.time()
    if state == "busy" and time.time() - since >= BUSY_PAGE_S:
        state = "busy-stuck"  # a new state, so it pages once; `since` keeps the first busy
    if state == "ok" and prev.get("state") == "ok" and not detail.startswith(("fast-forwarded", "merged")):
        return state  # the no-op tick: 16 targets x 288 ticks a day would bury the log
    # An unchanged held state is logged once, when it starts: the first live install logged
    # 5 diverged client trees on every tick, 1440 repeat lines a day (ASK-7062, after #1193).
    # ok is excluded: a fast-forward is ok -> ok and is the one line that says a tree moved
    # (PR #1194 review major: the first version of this guard swallowed it).
    # Which files a merge waits for is the news, so a changed list is a new line (ASK-7405).
    new_list = state == "unlanded" and detail != prev.get("detail")
    if new_page or new_list or not (state == prev.get("state") and state not in ("ok", "busy", "busy-stuck")):
        log(f"{name}: {state}: {detail}")
    # ONCE PER STATE SINCE THE LAST ok, not once per change from the previous tick. A
    # transient busy or fetch-failed tick between two dirty ticks re-paged the same dirt
    # (PR #1192 review minor 2). `paged` holds every state already delivered; only ok
    # clears it, so a condition that comes back after a real recovery pages again.
    paged = [] if state == "ok" else list(prev.get("paged", []))
    # The text each delivered page carried, kept so the recovery below can name the
    # SAME alert (ASK-2551). Re-deriving it from a later `detail` would give a
    # different message and the ticket the page opened would stay open.
    paged_msgs = {} if state == "ok" else dict(prev.get("paged_msgs", {}))
    said_at = {} if state == "ok" else dict(prev.get("said_at", {}))
    if state == "ok" and prev.get("paged"):
        # A real recovery after pages: close every ticket those pages opened. Only
        # a delivered page is in `paged`, so a state that never paged has nothing
        # to close, and slack-notify --recovered never opens a ticket.
        for pstate in prev["paged"]:
            pmsg = prev.get("paged_msgs", {}).get(pstate)
            if not pmsg:
                continue
            try:
                rc = subprocess.run(
                    ["bash", NOTIFY, "--recovered", pmsg,
                     f"checkout-follow {name} is ok again: {detail}"],
                    capture_output=True, timeout=120).returncode
            except (OSError, subprocess.TimeoutExpired):
                rc = 1
            if rc != 0:
                log(f"{name}: recovery report failed (rc {rc}); state kept at {prev.get('state')} so the next tick reports again")
                return prev.get("state", "ok")
    if (state not in ("ok", "busy") and target.get("page", True)
            and (key not in paged or time.time() - said_at.get(key, 0) >= RESAY_S)):
        # A repeat carries the text of the first page: a new one would open a second ticket
        # and the recovery below would close only one of them.
        msg = paged_msgs.get(key) or f"checkout-follow {state} for {name} ({target['path']}): {detail}"
        try:
            rc = subprocess.run(["bash", NOTIFY, msg], capture_output=True, timeout=120).returncode
        except (OSError, subprocess.TimeoutExpired):
            rc = 1
        if rc != 0:
            log(f"{name}: page failed (rc {rc}); state kept at {prev.get('state')} so the next tick pages again")
            return prev.get("state", "ok")
        if key not in paged:
            paged.append(key)
        paged_msgs[key] = msg
        said_at[key] = time.time()
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _state_file(name).with_suffix(".tmp")
    tmp.write_text(json.dumps({"state": state, "since": since, "detail": detail, "at": now_iso(),
                               "paged": paged, "paged_msgs": paged_msgs, "said_at": said_at}))
    os.replace(tmp, _state_file(name))
    return state


# ---- measuring ----------------------------------------------------------------------

def upstream_ref(path: str, upstream: str) -> str | None:
    # A DETACHED runner has no @{u}, so `detach` rows name the remote's default branch
    # instead. Measured 2026-12-16: a tree cut by `git worktree add --detach` DOES carry
    # refs/remotes/origin/HEAD, so the symbolic-ref is the normal path; the two rev-parse
    # fallbacks cover a clone made with --no-checkout, which has none. With neither the
    # caller gets no-upstream, never a guess: guessing moves a tree to the wrong branch.
    if upstream.endswith("/HEAD"):
        remote = upstream[: -len("/HEAD")]
        r = git(path, "symbolic-ref", "-q", f"refs/remotes/{remote}/HEAD")
        head = r.stdout.strip()
        if r.returncode == 0 and head.startswith("refs/remotes/"):
            return head[len("refs/remotes/"):]
        for fallback in (f"{remote}/main", f"{remote}/master"):
            if git(path, "rev-parse", "--verify", "-q", fallback + "^{commit}").returncode == 0:
                return fallback
        return None
    if upstream != "@{u}":
        return upstream
    r = git(path, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def fetch(path: str, ref: str) -> bool:
    remote, _, branch = ref.partition("/")
    try:
        r = git(path, "fetch", "-q", "--no-auto-maintenance", remote, branch, timeout=FETCH_S)
    except subprocess.TimeoutExpired:
        return False
    return r.returncode == 0


def heads(path: str, ref: str) -> tuple[str, str] | None:
    r = git(path, "rev-parse", "HEAD", ref + "^{commit}")
    lines = r.stdout.split()
    return (lines[0], lines[1]) if r.returncode == 0 and len(lines) == 2 else None


def count(path: str, rng: str) -> int:
    r = git(path, "rev-list", "--count", rng)
    return int(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip().isdigit() else -1


def running_labels() -> set[str]:
    """Labels launchd has a live pid for. `launchctl list` prints PID, status, label."""
    try:
        out = subprocess.run(["launchctl", "list"], capture_output=True, text=True,
                             timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return set()
    live = set()
    for line in out.splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) == 3 and parts[0].strip().isdigit():
            live.add(parts[2].strip())
    return live


def busy_labels(target: dict) -> list[str]:
    """The labels that run code from this target, from job-checkouts.json."""
    src = target.get("busy_labels_from")
    if not src:
        return []
    fname, _, key = src.partition(":")
    try:
        table = json.loads((HERE.parent / fname).read_text())
    except (OSError, ValueError):
        return []
    val = table.get(key, {})
    return sorted(val if isinstance(val, (list, dict)) else [])


# Two markers, one reader. kipi-update.run is held while ONE instance is applied; the
# skeleton marker is held for the WHOLE run, gates included (ASK-7106). Measured
# 2026-12-16 00:51Z: the leak gate raised ContainmentScopeBlocked ("repository index
# changed during containment validation") because this job fast-forwarded the skeleton
# in the same second, and the instance marker is not written until after the gates.
RUN_MARKER_NAMES = ("kipi-update.run", "kipi-update.skeleton.run")


def marker_live(path: str) -> bool:
    """kipi-update.sh's run markers: pid alive and stamp inside the bound. The marker, not
    pgrep: `pgrep -f kipi-update.sh` matched an agent's commit message and paged a false
    busy (ASK-7057). A marker from a dead pid or past the bound is a crashed run's
    leftover and is ignored."""
    r = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    for name in RUN_MARKER_NAMES:
        marker = Path(r.stdout.strip()) / name
        try:
            pid, stamp = marker.read_text().split()[:2]
            started = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            os.kill(int(pid), 0)
        except (OSError, ValueError):
            continue
        age = (datetime.now(timezone.utc) - started).total_seconds()
        if 0 <= age <= MARKER_MAX_AGE_S:
            return True
    return False


def unexpected_dirt(path: str, allow: list[str]) -> list[str]:
    r = git(path, "status", "--porcelain", "--untracked-files=no")
    out = []
    for line in r.stdout.splitlines():
        p = line[3:].split(" -> ")[-1].strip('"')
        if not any(p == a or (a.endswith("/") and p.startswith(a)) for a in allow):
            out.append(p)
    return out


def dirty_paths(path: str) -> list[str] | None:
    """Every path `git status --porcelain` names, untracked included (an untracked file the
    merge would add is in its way too)."""
    r = git(path, "status", "--porcelain", "-z", "--no-renames", timeout=300)
    if r.returncode != 0:
        return None
    return [e[3:] for e in r.stdout.split("\0") if len(e) > 3]


def hook_running(path: str) -> bool:
    """auto-commit.py from this tree is running. Matched on argv0 or the first non-flag
    argument, never the whole command text: a bare-text match is what paged a false busy
    on an agent's commit message (ASK-7057)."""
    hook = str(Path(path) / "q-system" / "hooks" / "auto-commit.py")
    try:
        out = subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True,
                             timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    for line in out.splitlines():
        args = line.split()
        if not args:
            continue
        if args[0] == hook:
            return True
        rest = [a for a in args[1:] if not a.startswith("-")]
        if rest and rest[0] == hook:
            return True
    return False


def take_marker(path: str) -> Path | None:
    """kipi-update.sh's run marker, held for the merge: the fleet sync commits into this
    same tree, and two writers on one index is the race follow_main.sh held it for."""
    r = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    marker = Path(r.stdout.strip()) / "kipi-update.run"
    # A dead pid or an old stamp is a crashed run's leftover (a SIGKILL mid-merge leaves
    # this script's own). kipi-update.sh and auto-commit.py replace it; refusing on it
    # wedged the row forever as "taken at the same moment" (PR #1195 review major).
    if marker.exists() and not marker_live(path):
        try:
            marker.unlink()
        except OSError:
            pass
    try:
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except OSError:
        return None
    with os.fdopen(fd, "w") as f:
        f.write(f"{os.getpid()} {now_iso()}\n")
    return marker


def release_marker(marker: Path) -> None:
    try:
        if marker.read_text().split()[0] == str(os.getpid()):
            marker.unlink()
    except (OSError, IndexError):
        pass


@functools.cache  # skeleton_bytes keeps kipi-system's history in memory; loaded per file it was read 675 times
def _load(stem: str):
    spec = importlib.util.spec_from_file_location("_" + stem.replace("-", "_"), HERE / f"{stem}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---- files a known machine wrote (ASK-6093) -------------------------------------------
# The scar. PR #1036 merged a CLAUDE.md section with no Rule-ID. After every tool call the
# rule gate (gates/rule-gate/rule_gate.py) put the installed text back, and every tick here
# read that as somebody's edit. Each was right alone; together they never ended, and on
# 2026-12-22 the skeleton sat 27 behind. THE PROOF IS THE BYTES PLUS THE GATE'S OWN RECORD:
# the file must equal what the gate writes from HEAD, and each replaced section must be in
# its quarantine record for this path. One other byte is somebody's edit, and it holds.

def _bytes(f: Path) -> bytes | None:
    try:
        return f.read_bytes()
    except OSError:
        return None


def head_bytes(path: str, rel: str) -> bytes | None:
    r = subprocess.run(["git", "-C", path, "show", f"HEAD:{rel}"], env=_env(), capture_output=True,
                       timeout=60)
    return r.stdout if r.returncode == 0 else None


def is_gate_revert(path: str, rel: str) -> bool:
    src = TREE / "gates" / "rule-gate" / "rule_gate.py"
    f = Path(path) / rel
    head = head_bytes(path, rel)
    if not src.is_file() or f.is_symlink() or head is None:
        return False
    if git(path, "diff", "--cached", "--quiet", "HEAD", "--", rel).returncode != 0:
        return False  # the gate never stages
    spec = importlib.util.spec_from_file_location("_rule_gate", src)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    names = {str(f), os.path.realpath(f)}
    record = ""
    for q in Path(gate.QUAR).glob("*.md"):
        # The gate's own file name: <stamp>-<path with odd characters as _>, last 80 kept.
        if not any(q.name.endswith("-" + gate.re.sub(r"[^A-Za-z0-9._-]", "_", n)[-80:] + ".md")
                   for n in names):
            continue
        first, _, rest = gate.read_text(q).partition("\n")
        if any(first.startswith(f"<!-- removed by rule_gate from {n} at ") for n in names):
            record += rest + "\n"
    now = _bytes(f)
    here = {gate.shash(h, b) for h, b in gate.sections((now or b"").decode("utf-8", "replace"))}
    was = gate.baseline_file_sections(str(f))
    out, hit = [], False
    for h, b in gate.sections(head.decode("utf-8", "replace")):
        text = b if h == "(preamble)" else h + "\n" + b
        if gate.shash(h, b) not in here and text in record:
            hit = True
            if h in was:
                out.append((h, was[h]))
        else:
            out.append((h, b))
    if not hit:
        return False
    # repair_file()'s own join, and its two ends when no section is left.
    want = "\n".join(((h + "\n") if h != "(preamble)" else "") + b for h, b in out).rstrip() + "\n"
    if not want.strip():
        want = gate.baseline_text(str(f)) or None
    return now == (want.encode() if want else None)


def keep_copy(target: dict, rel: str, data: bytes) -> Path:
    """Named by content, so the same bytes levelled twice keep one copy."""
    d = STATE_DIR / "levelled"
    d.mkdir(parents=True, exist_ok=True)
    # A file name holds 255 bytes, and a path may be longer: its tail says enough.
    tail = rel.replace("/", "_").encode()[-150:].decode(errors="ignore")
    f = d / f"{target['name']}-{hashlib.sha256(data).hexdigest()[:12]}-{tail}"
    f.write_bytes(data)
    return f


def split_dirt(path: str, rels: list[str]) -> tuple[list[str], list[str], str]:
    """(paths that hold, the gate's own reverts, a note for a hold). Touches nothing: a tree
    that is not going to move is left as it is."""
    ours = [r for r in rels if is_gate_revert(path, r)]
    note = f"; {', '.join(ours)} is the rule gate's own revert and does not hold" if ours else ""
    return [r for r in rels if r not in ours], ours, note


def level(target: dict, path: str, ours: list[str], ref: str) -> str:
    """Take the gate's reverts out of the move's way, right before the move.

    STAGED AT THE TARGET'S VERSION, NOT RESTORED TO HEAD. The first deployed run (2026-12-22
    17:56:18) restored HEAD's text, a session's tool call made the gate revert it in the same
    second, and git refused. When the index already holds the target's version git leaves
    the working copy alone, so what the gate writes mid-move no longer matters."""
    if not ours:
        return ""
    for r in ours:
        now = _bytes(Path(path) / r)
        if now is not None:
            keep_copy(target, r, now)
        if git(path, "checkout", "-q", ref, "--", r).returncode != 0:  # the target drops it
            git(path, "checkout", "-q", "HEAD", "--", r)
    return (f"; levelled {', '.join(ours)}, which the rule gate had reverted "
            f"(copy in {STATE_DIR / 'levelled'})")


def unlevel(path: str, ours: list[str]) -> None:
    """The move was refused: leave nothing staged."""
    for r in ours:
        git(path, "checkout", "-q", "HEAD", "--", r)


# The row kipi-new-instance.sh appends, key for key.
NEW_ROW_KEYS = ["name", "path", "subtree_prefix", "instance_q_dir", "type", "has_git"]


def carried_rows(path: str, ref: str, rel: str) -> tuple[bytes, bytes, int] | None:
    """(local bytes, bytes to write after the move, rows carried), or None to let git decide.

    The skeleton's instance-registry.json holds machine-local rows the public origin never
    carries (ASK-7012), so it is dirty by design, and `merge --ff-only` refuses the day origin
    changes the file too. That was the next hold behind the rule gate's. Untracking the file
    is the wider fix and was closed at the review cap four times (ASK-2860, PR #1071).
    ONLY APPENDED ROWS IN THE WRITER'S OWN SHAPE are carried. Any other difference is an edit."""
    r = git(path, "show", f"{ref}:{rel}")
    local = _bytes(Path(path) / rel)
    try:
        base, mine, theirs = json.loads(head_bytes(path, rel)), json.loads(local), json.loads(r.stdout)
        n = len(base["instances"])
        rows = mine["instances"][n:]
        named = {row.get("name") for v in theirs.values() if isinstance(v, list)
                 for row in v if isinstance(row, dict)}
        if (not rows or dict(mine, instances=mine["instances"][:n]) != base
                or any(list(row) != NEW_ROW_KEYS or row["name"] in named for row in rows)):
            return None
        theirs["instances"] += rows
    except (TypeError, ValueError, KeyError, AttributeError):
        return None
    return local, (json.dumps(theirs, indent=2) + "\n").encode(), len(rows)


def ledger_attrs() -> list[str]:
    """pr-restack.py's flags for the append-only ledgers (merge=union), not a second copy.

    The scar (ASK-7575). From 2026-12-21 the consulting checkout was held on
    .prd-os/receipts.jsonl, a ledger both sides append to. kipi-update.sh ships an instance
    no .gitattributes, so git saw a plain conflict. pr-restack.py had already solved that
    for pull requests (PR #1402); this merge was never given the same layer."""
    return _load("pr-restack").skeleton_attrs_args()


# ---- one file at a time (ASK-7953) -----------------------------------------------------
# The scar. Three merged fixes (consulting #1099 and #1100, kipi-system #1484) each removed one
# reason, and consulting's checkout stayed held from 2026-12-15 to 12-23, because every rule
# here was all or nothing: one document whose two copies differed by a final newline held 147
# commits, and so did one staged file whose edit was already on main. Now each file is decided
# by itself, and the commits that do not touch it move.
#
# TWO RULES, BOTH FROM THE FIRST REVIEW OF PR #1539.
# 1. "The other side already has this edit" is git's own 3-way answer or equal bytes, never a
#    count of lines. The first version compared the versions as bags of lines, so a moved line,
#    or a line main added somewhere else, read as already there and his edit was replaced.
# 2. The whole plan is on disk before the checkout moves, and land() is the one place that
#    finishes it, in this run or the next. The first version moved, then wrote: a stop between
#    the two left his files on the old text with no record, and the next tick said ok.

# What one tick may add to a conflict's age: the interval is 300 s, so a night asleep is not
# time in which anybody could have answered the page.
TICK_CAP_S = 900
REFRESH_RETRY_S = 900
SIDE_ROWS = ("-kept", "-derived")


def git_bytes(path: str, *args, data: bytes | None = None, env=None) -> bytes:
    r = subprocess.run(["git", "-C", str(path), *args], env=_env(env), input=data,
                       capture_output=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(f"git {args[0]}: {r.stderr.decode(errors='replace').strip()[:200]}")
    return r.stdout


def show(path: str, spec: str) -> bytes | None:
    r = subprocess.run(["git", "-C", str(path), "cat-file", "blob", spec], env=_env(),
                       capture_output=True, timeout=60)
    return r.stdout if r.returncode == 0 else None


def store(path: str, data: bytes) -> str:
    return git_bytes(path, "hash-object", "-w", "--stdin", data=data).decode().strip()


def entries(path: str, ref: str, rels: list[str]) -> dict[str, str]:
    """rel -> "mode blob" at ref."""
    out = {}
    for i in range(0, len(rels), 200):
        raw = git_bytes(path, "--literal-pathspecs", "ls-tree", "-z", ref, "--", *rels[i:i + 200])
        for row in filter(None, os.fsdecode(raw).split("\0")):
            meta, rel = row.split("\t", 1)
            mode, kind, blob = meta.split()
            if kind == "blob":
                out[rel] = f"{mode} {blob}"
    return out


def index_entries(path: str, rels: list[str]) -> dict[str, str]:
    """rel -> "mode blob" in the index."""
    out = {}
    for i in range(0, len(rels), 200):
        raw = git_bytes(path, "--literal-pathspecs", "ls-files", "-s", "-z", "--", *rels[i:i + 200])
        for row in filter(None, os.fsdecode(raw).split("\0")):
            meta, rel = row.split("\t", 1)
            mode, blob, stage = meta.split()
            if stage == "0" and rel in rels:
                out[rel] = f"{mode} {blob}"
    return out


def set_index(path: str, want: dict[str, str | None], env=None) -> None:
    """All of them or none: one git process, so one index.lock. Entry by entry, a lock taken
    half way left the upstream's version staged for the files already done (PR #1539 review)."""
    if want:
        git_bytes(path, "update-index", "-z", "--index-info", env=env, data=b"".join(
            os.fsencode(f"{e or '0 ' + '0' * 40}\t{p}\0") for p, e in want.items()))


def edit_tree(path: str, tree: str, take: dict[str, str | None]) -> str:
    """`tree` with each path set to its entry (None removes it), through a throwaway index."""
    with tempfile.TemporaryDirectory() as d:
        env = {"GIT_INDEX_FILE": f"{d}/index"}
        git_bytes(path, "read-tree", tree, env=env)
        set_index(path, take, env)
        return git_bytes(path, "write-tree", env=env).decode().strip()


def merge_rows(base: bytes | None, mine: bytes, theirs: bytes, key: str) -> bytes | None:
    """A JSON-lines ledger both sides wrote: 3-way per row. None when one row changed on both
    sides, or a line is not a row with `key`: then it is not this script's to decide."""
    def rows(raw):
        out = {}
        for line in (raw or b"").splitlines():
            if line.strip():
                k = json.loads(line)[key]
                if k in out:
                    raise ValueError(f"two rows with {key} {k}")
                out[k] = line
        return out
    try:
        b, m, t = rows(base), rows(mine), rows(theirs)
    except (ValueError, KeyError, TypeError):
        return None
    out = {}
    for k in list(t) + [k for k in m if k not in t]:
        was, his, new = b.get(k), m.get(k), t.get(k)
        if his != new and was not in (his, new):
            return None
        pick = new if his == was else his
        if pick is not None:
            out[k] = pick
    if out == m:
        return mine  # it holds every row already: a live job may have this file open
    return b"".join(line + b"\n" for line in out.values())


def merge_lines(base: bytes, mine: bytes, theirs: bytes) -> bytes | None:
    """git's own 3-way on one file, or None on a conflict or a binary file."""
    with tempfile.TemporaryDirectory() as d:
        names = []
        for n, raw in (("mine", mine), ("base", base), ("theirs", theirs)):
            (Path(d) / n).write_bytes(raw)
            names.append(str(Path(d) / n))
        r = subprocess.run(["git", "merge-file", "-p", *names], env=_env(), capture_output=True,
                           timeout=60)
    return r.stdout if r.returncode == 0 else None


def settle_file(target: dict, rel: str, base: bytes | None, mine: bytes, theirs: bytes) -> bytes | None:
    """The bytes that hold both edits, or None: they collide. THE ONE ANSWER every caller asks:
    his file on disk, his staged version, and a ledger committed on both sides. A result equal
    to `theirs` is what "the upstream already has his edit" means here, and nothing else is."""
    if theirs in (mine, base):
        return mine
    if mine == base:
        return theirs
    key = target.get("row_keys", {}).get(rel)
    if key:
        return merge_rows(base, mine, theirs, key)
    if base is None:
        # Both sides added it, so git has nothing to merge from. The upstream's holds his when it
        # has every line of his IN THE SAME ORDER: it only added to it.
        rest = iter(theirs.splitlines())
        return theirs if all(line in rest for line in mine.splitlines()) else None
    return merge_lines(base, mine, theirs)


# ---- the records beside the state ------------------------------------------------------

def notes_file(target: dict) -> Path:
    return STATE_DIR / f"{target['name']}.files.json"


def move_file(target: dict) -> Path:
    return STATE_DIR / f"{target['name']}.move.json"


def read_json(f: Path) -> dict:
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return {}


def write_json(f: Path, doc: dict) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    with open(tmp, "w") as out:
        json.dump(doc, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, f)


def read_notes(target: dict) -> dict:
    """{"conflict": {path: {"local": entry, "held": seconds or None, "at"}},
        "kept": {path: {"since", "base": "commit:path"}},
        "refresh": {derived input: time of the last try}}"""
    return read_json(notes_file(target))


def write_notes(target: dict, notes: dict) -> None:
    write_json(notes_file(target), notes)


def report_kept(target: dict, path: str) -> None:
    """A file kept back holds no commit, but it is old text for as long as it stays. Past
    SETTLE_S it is one ticket a builder can do: a PR that puts his lines on the upstream.

    It ends only when the file equals the upstream's. Equal to HEAD is not the end: the
    checkout's own auto-commit can commit it, and then local main carries the old text."""
    notes, up = read_notes(target), target["upstream"]
    kept = {}
    for p, k in notes.get("kept", {}).items():
        now, theirs = _bytes(Path(path) / p), show(path, f"{up}:{p}")
        if None not in (now, theirs) and now != theirs:
            kept[p] = k
    if kept != notes.get("kept", {}):
        write_notes(target, dict(notes, kept=kept))
    old = sorted(p for p, k in kept.items() if time.time() - k["since"] >= SETTLE_S)
    row = dict(target, name=f"{target['name']}-kept")
    if old:
        outcome(row, "kept", f"{len(old)} file(s) here hold edits on lines {up} also changed: "
                f"{', '.join(old[:8])}. To do: open a PR on that repo that adds to {up} the lines of his "
                f"that `git -C {path} diff {up} -- <file>` shows, and put the output of `git hash-object "
                "<file>` for his copy in the commit message. checkout-follow.py reads that id and then "
                "takes the merged file here by itself")
    elif read_state(row["name"]).get("state") != "ok":
        outcome(row, "ok", "no file is kept back")


def carried(path: str, ref: str, rel: str, since: str, mine: bytes) -> bool:
    """A commit on `ref` that changes this file names these exact bytes: the PR the page above
    asks for. Whoever wrote it looked at his copy and placed his lines, which no comparison of
    texts can prove once both sides changed the same lines. A later edit has another id."""
    blob = git_bytes(path, "hash-object", "--stdin", data=mine).decode().strip()
    return bool(git_bytes(path, "--literal-pathspecs", "log", "--format=%H", "-F", f"--grep={blob}",
                          f"{since}..{ref}", "--", rel).strip())


def skeletons_own(p: str, entry: str) -> bool:
    try:
        return _load("skeleton_bytes").is_skeletons(
            os.environ.get("KIPI_CHECKOUT_FOLLOW_SKELETON", str(TREE)), p, entry)
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        return False  # could not look is not "it is the skeleton's"


def upstream_wins(p: str, entry: str | None) -> bool:
    """True when the upstream's version of a file must not lose to a synced copy: it is work
    kipi-system never held, or it is what kipi-system's main holds today."""
    if not entry:
        return False
    if not skeletons_own(p, entry):
        return True
    sb, skeleton = _load("skeleton_bytes"), os.environ.get("KIPI_CHECKOUT_FOLLOW_SKELETON", str(TREE))
    try:
        return git(skeleton, "rev-parse", f"{sb.main_ref(skeleton)}:{p}").stdout.strip() == entry.split()[1]
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        return False


# ---- the merge -------------------------------------------------------------------------

def merged_tree(target: dict, path: str, head: str, ref: str) -> tuple[str | None, list[str], list[str], str]:
    """(tree, conflicts that hold, notes for the log, error). Writes objects and notes only.

    Git already said these paths do not merge, so each one takes ONE side's whole file:
      * the local bytes are the skeleton's own     -> the upstream's when that is a project's
        merged work or kipi-system's version of today, else local. Until 2026-12-23 local always
        won, and that put an older linear-worker.sh over two merged tickets in consulting's
        checkout (ASK-7405). The local bytes are never lost: kipi-system has them.
    and, on a row with `"conflicts": "settle"`:
      * a session document (SESSION_DOCS)          -> local
      * a `row_keys` ledger                        -> both sides' rows
      * a `derived` output                         -> the upstream's, and the generator runs
      * anything else holds until it was held SETTLE_S with the page delivered, then the
        upstream's: code has one writer, a PR on origin. The local version stays in this
        checkout's history and in `levelled`. A new local commit on it starts a new hold."""
    mt = git(path, *ledger_attrs(), "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z",
             head, ref, timeout=300)
    fields = [f for f in mt.stdout.split("\0") if f]
    if mt.returncode not in (0, 1) or not fields:
        return None, [], [], f"git merge-tree exited {mt.returncode}: {(mt.stderr or '').strip()[:200]}"
    tree, paths = fields[0], sorted(set(fields[1:])) if mt.returncode == 1 else []
    notes, now = read_notes(target), time.time()
    seen, take, hold, say = {}, {}, [], []
    base = git(path, "merge-base", head, ref).stdout.strip()
    ours, theirs = entries(path, head, paths), entries(path, ref, paths)
    settle = target.get("conflicts") == "settle"
    outputs = {p for d in target.get("derived", []) for p in d["outputs"]}
    for p in paths:
        o, t = ours.get(p), theirs.get(p)
        if o and skeletons_own(p, o):
            if upstream_wins(p, t):
                take[p] = t
                say.append(f"took {ref}'s version of {p} over the synced one here")
                continue
            take[p] = o
            say.append(f"kept the skeleton's version here of {p}")
            continue
        if settle and o and p.startswith(SESSION_DOCS):
            take[p] = o
            say.append(f"kept the local session document {p}")
            continue
        if settle and o and t and p in target.get("row_keys", {}):
            both = settle_file(target, p, show(path, f"{base}:{p}"), show(path, f"{head}:{p}"),
                               show(path, f"{ref}:{p}"))
            if both is not None:
                take[p] = f"{t.split()[0]} {store(path, both)}"
                say.append(f"{p}: holds both sides' rows")
                continue
        if settle and t and p in outputs:
            take[p] = t
            say.append(f"{p}: generated, made again after the move")
            continue
        was = notes.get("conflict", {}).get(p, {})
        held = was.get("held") if was.get("local") == o else None
        if held is not None:
            held += min(max(now - was["at"], 0), TICK_CAP_S)
        seen[p] = {"local": o, "held": held, "at": now}
        if settle and (o or t) and held is not None and held >= SETTLE_S:
            take[p] = t
            where = f" (local copy in {keep_copy(target, p, show(path, f'{head}:{p}'))})" if o else ""
            say.append(f"{p}: held past {SETTLE_S // 3600}h, took {ref}'s version{where}")
        else:
            hold.append(p)
    # Git joins two versions of one file line by line when they do not conflict. When both are
    # kipi-system's, the result is a file kipi-system never had. On 2026-12-23 that put a
    # retired row back into hold-label-consumers.json of one project.
    if not hold:
        two = [set(git(path, "diff", "--name-only", "-z", "--no-renames", base, side, timeout=300).stdout.split("\0"))
               for side in (head, ref)]
        both = sorted((two[0] & two[1]) - {""} - set(paths))
        ours, theirs, joined = entries(path, head, both), entries(path, ref, both), entries(path, tree, both)
        for p, got in joined.items():
            o, t = ours.get(p), theirs.get(p)
            if o and t and got not in (o, t) and skeletons_own(p, o) and skeletons_own(p, t):
                take[p] = t if upstream_wins(p, t) else o
                say.append(f"{p}: one kipi-system version, not a mixture of two")
    if seen or notes.get("conflict"):
        write_notes(target, dict(notes, conflict=seen))
    if hold:
        return None, hold, [], ""
    return (edit_tree(path, tree, take) if take else tree), [], say, ""


def page_conflict(target: dict, ref: str, behind: int, held: list[str]) -> str:
    """The hold's clock starts when a page that names the file was delivered. A file that joins
    a hold already paged, or a new local commit on one, is a new page."""
    text = f"{behind} behind {ref}, not merged: local commits conflict with it in "
    if target.get("conflicts") != "settle":
        return outcome(target, "conflict", f"{text}{len(held)} path(s): {', '.join(held[:8])}")
    seen = read_notes(target)["conflict"]
    fresh = [p for p in held if seen[p]["held"] is None]
    if not fresh:
        return outcome(target, "conflict", f"{text}{len(held)} path(s)")
    key = "conflict:" + hashlib.sha256(json.dumps([(p, seen[p]["local"]) for p in fresh]).encode()).hexdigest()[:12]
    kept = outcome(target, "conflict", f"{text}{len(fresh)} path(s): {', '.join(fresh)}. Next: "
                   f"checkout-follow.py takes {ref}'s version once this was held for {SETTLE_S // 3600}h "
                   "with this Mac awake, and keeps a copy of the local one", key=key)
    if key in read_state(target["name"]).get("paged", []) or not target.get("page", True):
        notes, now = read_notes(target), time.time()
        for p in fresh:
            notes["conflict"][p].update(held=0, at=now)
        write_notes(target, notes)
    return kept


def executable(entry: str | None) -> bool:
    return bool(entry) and entry.split()[0] == "100755"


def plan_files(target: dict, path: str, head: str, ref: str, tree: str,
               hits: list[str]) -> tuple[dict, list[str], list[str]]:
    """({path: plan}, paths that still hold, the rule gate's own reverts). Writes objects only.

    A plan, all of it plain data so it can be read back from the move record:
      mine, want  blob ids: his bytes, and the bytes to write (None: leave the file alone)
      kept        his edit collides with the upstream's, so his copy stays
      base        what his edit was made on, as "commit:path"
      entry       the merge's entry; index, staged: the index entry before the move and the
                  one to put back after it ("-" when nothing was staged)
      fixed       the decision does not come from his edit, so a newer write is left alone
      mode        his file's mode is HEAD's, so it follows the merge's"""
    notes_kept = read_notes(target).get("kept", {})
    old, new, idx = entries(path, head, hits), entries(path, tree, hits), index_entries(path, hits)
    plan, hold, gates = {}, [], [p for p in hits if is_gate_revert(path, p)]
    for p in hits:
        f = Path(path) / p
        mine = _bytes(f)
        if f.is_symlink() or f.is_dir() or (mine is None and f.exists()) \
                or new.get(p, "100644").split()[0] not in ("100644", "100755"):
            hold.append(p)  # a directory or a link where the other side has a file
            continue
        base = notes_kept[p]["base"] if p in notes_kept else f"{head}:{p}"
        theirs = show(path, f"{tree}:{p}") if p in new else None
        was = show(path, base)
        row = {"mine": store(path, mine) if mine is not None else None, "want": None, "kept": False,
               "base": base, "entry": new.get(p), "index": idx.get(p), "staged": "-",
               "fixed": p in gates, "mode": mine is not None and p in old
               and bool(f.stat().st_mode & 0o100) == executable(old[p])}
        # He deleted it, or the upstream stopped tracking a file something here still writes
        # (feed.xml, 2026-12-15): what is on disk stays as it is.
        if mine is not None and theirs is not None:
            if p in gates or (p in notes_kept and carried(path, ref, p, base.split(":")[0], mine)):
                want = theirs
            else:
                want = settle_file(target, p, was, mine, theirs)
            row["kept"] = want is None
            row["want"] = store(path, want) if want is not None else None
        if theirs is not None and idx.get(p) != old.get(p):
            staged = show(path, idx[p].split()[1]) if p in idx else None
            if staged is None:
                row["staged"] = None  # he staged the deletion
            elif staged != mine or row["want"] is None:
                both = settle_file(target, p, was, staged, theirs)
                row["staged"] = idx[p] if both is None else f"{idx[p].split()[0]} {store(path, both)}"
            else:
                row["staged"] = f"{idx[p].split()[0]} {row['want']}"
        plan[p] = row
    # A generated file follows its input, never a merge of two runs' numbers.
    for d in target.get("derived", []):
        src = d["input"]
        upstreams = show(path, f"{tree}:{src}")
        if src in plan:
            final = show(path, plan[src]["want"] or plan[src]["mine"] or "-")
        else:
            final = _bytes(Path(path) / src)
            if final == show(path, f"{head}:{src}"):
                final = upstreams  # clean here, so the move writes the upstream's
        for p in d["outputs"]:
            if p in plan and plan[p]["mine"] and p in new:
                row = plan[p]
                row.update(kept=False, fixed=True, want=new[p].split()[1] if final == upstreams else None)
                if row["staged"] != "-":
                    row["staged"] = "-" if row["want"] else row["index"]
    return plan, hold, gates


def keep_copies(target: dict, path: str, plan: dict) -> None:
    head = entries(path, "HEAD", list(plan))
    for p, row in plan.items():
        # What HEAD holds is in the history already.
        for blob in {row["mine"], (row["index"] or "").split(" ")[-1]} - {None, "", head.get(p, "").split(" ")[-1]}:
            if f"100644 {blob}" != row["entry"]:
                keep_copy(target, p, show(path, blob))


def in_the_way(target: dict, path: str, ref: str) -> list[str]:
    """What an --ff-only move refuses on and this script can decide: a file here that git does not
    track and `ref` adds (git refuses even on equal bytes), and a file kept back earlier."""
    def names(*extra):
        raw = git_bytes(path, "diff", "--name-only", "-z", "--no-renames", *extra, "HEAD", ref)
        return [p for p in os.fsdecode(raw).split("\0") if p]
    adds = [p for p in names("--diff-filter=A") if os.path.lexists(os.path.join(path, p))]
    tracked = index_entries(path, adds)
    kept = read_notes(target).get("kept", {})
    return sorted({p for p in adds if p not in tracked} | ({*names()} & {*kept} if kept else set()))


def write_file(f: Path, data: bytes, expect: bytes, mode: int | None) -> bool:
    """Replace f only while it still holds the bytes that were decided on."""
    tmp = f.with_name(f".{hashlib.sha256(f.name.encode()).hexdigest()[:8]}.follow-tmp")
    try:
        tmp.write_bytes(data)
        os.chmod(tmp, f.stat().st_mode & 0o7777 if mode is None else mode)
        if _bytes(f) != expect:
            return False
        os.replace(tmp, f)
        return True
    finally:
        tmp.unlink(missing_ok=True)


def rewritten(path: str, ref: str) -> bool:
    """True when `ref` was force-moved after this checkout took a commit from it: a merge would
    bring back commits their author removed. Only a proven case counts, a tip this Mac once
    fetched that HEAD holds and `ref` no longer does. The reflog is short, so silence is a no.
    It is over once HEAD also holds the tip that replaced it: a person merged the two."""
    tips = git(path, "reflog", "show", "--format=%H", "-n", "50", ref).stdout.split()
    held = lambda sha, tip: git(path, "merge-base", "--is-ancestor", sha, tip).returncode == 0  # noqa: E731
    return any(held(old, "HEAD") and not held(old, ref) and not held(new, "HEAD")
               for new, old in zip(tips, tips[1:]))


def unlanded(path: str, head: str, ref: str) -> list[str]:
    """The files this merge would bring here that the next sync would write over or delete.

    While such work is only on the project's GitHub branch, a sync of this checkout cannot
    touch it. So the merge waits until kipi-system's main has it, and then goes by itself.
    Measured 2026-12-23: one of 13 projects, three files. The rule is skeleton_bytes.unlanded,
    and skeleton_bytes.py holds it for any other reader."""
    base = git(path, "merge-base", head, ref).stdout.strip()
    diff = git(path, "diff", "--name-only", "-z", "--no-renames", base, ref, timeout=300)
    if not base or diff.returncode != 0:
        raise RuntimeError(f"could not list what {ref} changed")
    paths = [p for p in diff.stdout.split("\0") if p]
    if not paths:
        return []
    here, there = entries(path, head, paths), entries(path, ref, paths)
    return _load("skeleton_bytes").unlanded(
        {p: e for p, e in there.items() if e != here.get(p)},
        os.environ.get("KIPI_CHECKOUT_FOLLOW_SKELETON", str(TREE)))


def hidden_work(path: str, head: str, ref: str) -> dict[str, str]:
    """path -> `ref`'s entry, for each file an earlier merge of THIS script settled the wrong way:
    it kept the synced copy over what the upstream had just changed, and git never offers that
    change again. A file that any later commit wrote is not one. That covers a sync, and this
    repair itself, so a file comes back once: without that, a sync that rewrites the same bytes
    and this repair would take turns every day (PR #1600, review round 1).

    A file kipi-system never held comes back too, on a row that merges such files anyway. In
    consulting that is one more voiceloop file on top of three the updater already refuses for."""
    diff = git(path, "diff", "--name-only", "-z", "--no-renames", ref, head, timeout=300)
    paths = [p for p in diff.stdout.split("\0") if p]
    here, there = entries(path, head, paths), entries(path, ref, paths)
    left = {p for p in here if p in there and skeletons_own(p, here[p]) and upstream_wins(p, there[p])}
    out = {}
    log_ = git(path, "log", "--first-parent", "--merges", "--since=30.days", "--grep=(checkout-follow)$",
               "--format=%H %P", head).stdout
    for row in log_.splitlines() if left else []:
        merge, one, two = row.split()[:3]
        base = git(path, "merge-base", one, two).stdout.strip()
        want = sorted(left)
        m, a, b, c = (entries(path, r, want) for r in (merge, one, two, base))
        kept = [p for p in want if m.get(p) == a.get(p) and b.get(p) not in (None, c.get(p), m.get(p))]
        # A checkout that already holds the upstream's change plus a newer line merges to its own
        # bytes too. Nothing was dropped there, and putting the upstream's file back took the newer
        # line away on the next tick. So git merges the two parents again: only a file it would
        # have settled otherwise was dropped here (ASK-7405, review before round 6).
        agreed = same_as_git(path, one, two, {p: m.get(p) for p in kept}) if kept else set()
        for p in kept:
            if (p not in agreed
                    and not git(path, "log", "--first-parent", "-1", "--format=%H", f"{merge}..{head}", "--", p).stdout):
                out[p] = there[p]
                left.discard(p)
    return out


def same_as_git(path: str, one: str, two: str, have: dict[str, str | None]) -> set[str]:
    """The paths of `have` that git's own merge of `one` and `two` settles, with no conflict, to
    that same entry. A conflict never counts: for a binary file git leaves our side in the tree."""
    mt = git(path, *ledger_attrs(), "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z",
             one, two, timeout=300)
    fields = [f for f in mt.stdout.split("\0") if f]
    if mt.returncode not in (0, 1) or not fields:
        raise RuntimeError(f"git merge-tree of {one[:9]} and {two[:9]} exited {mt.returncode}")
    own = entries(path, fields[0], sorted(have))
    return {p for p, e in have.items() if p not in fields[1:] and own.get(p) == e}


def put_back(target: dict, path: str, head: str, ref: str) -> str:
    """Bring those files to `ref`'s version, as one new commit. "" when there is none."""
    memo = STATE_DIR / f"{target['name']}.putback.json"
    seen = {"head": head, "ref": git(path, "rev-parse", ref).stdout.strip()}
    if read_json(memo) == seen:
        return ""
    if not hidden_work(path, head, ref):  # asked before the claim: a tree with nothing to put
        write_json(memo, seen)            # back is not reported as busy or off its branch
        return ""
    marker, busy = claim(target, path)
    if marker is None:
        return busy
    try:
        head, dirty = git(path, "rev-parse", "HEAD").stdout.strip(), dirty_paths(path)
        if dirty is None:
            return outcome(target, "measure-failed", "could not list the dirty paths")
        take = {p: e for p, e in hidden_work(path, head, ref).items() if p not in dirty}
        if not take:
            return ""
        names = ", ".join(sorted(take))
        new = git_bytes(path, "commit-tree", edit_tree(path, head, take), "-p", head, "-m",
                        f"Put back {ref}'s merged version of {names} (checkout-follow, ASK-7405)").decode().strip()
        r = git(path, "merge", "--ff-only", "-q", new, timeout=300)
        if r.returncode != 0:
            return outcome(target, "refused", f"putting back {names} was refused, no file changed: "
                                              f"{(r.stderr or r.stdout).strip()[:200]}")
        log(f"{target['name']}: put back {ref}'s merged version of {names}, which an earlier merge here replaced")
        return ""
    finally:
        release_marker(marker)


def merge_follow(target: dict, path: str, ref: str, behind: int) -> str:
    """Merge `ref` into local main. Replaces follow_main.sh (ASK-7062 step 6).

    The merge commit is built in the object store and the checkout FAST-FORWARDS to it. That is
    what lets a dirty or staged file stay where it is: a true `git merge` refuses on any staged
    path, while a fast-forward leaves alone a path whose index entry already is the target's.
    So no edit is ever stashed or taken off the disk, and a job writing its file mid-move keeps
    its write."""
    # The marker is held from before HEAD is read: a second run that finished between this
    # one's plan and its move left a stale plan to be written (PR #1539 review).
    marker, busy = claim(target, path)
    if marker is None:
        return busy
    try:
        return merge_locked(target, path, ref, behind)
    finally:
        release_marker(marker)


def claim(target: dict, path: str) -> tuple[Path | None, str]:
    """(the run marker, "") when this tree is this script's to change, else (None, outcome)."""
    branch = target.get("branch", "main")
    cur = git(path, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
    if cur != branch:
        return None, outcome(target, "off-branch", f"HEAD is {cur or 'detached'}, not {branch}; left alone")
    gitdir = Path(git(path, "rev-parse", "--absolute-git-dir").stdout.strip())
    ops = [m for m in GIT_OPS if (gitdir / m).exists()]
    if ops:
        return None, outcome(target, "busy", f"{', '.join(ops)} present; a git operation is in flight")
    if git(path, "ls-files", "-u").stdout.strip():
        return None, outcome(target, "busy", "the index has unresolved conflicts; a git operation is in flight")
    if marker_live(path):
        return None, outcome(target, "busy", "kipi-update.sh's run marker is held")
    if hook_running(path):
        return None, outcome(target, "busy", "auto-commit.py is running in this tree")
    marker = take_marker(path)
    if marker is None:
        return None, outcome(target, "busy", "kipi-update.sh's run marker was taken at the same moment")
    return marker, ""


def merge_locked(target: dict, path: str, ref: str, behind: int) -> str:
    head = git(path, "rev-parse", "HEAD").stdout.strip()
    tree, held, say, err = merged_tree(target, path, head, ref)
    if err:
        return outcome(target, "measure-failed", err)
    if held:
        return page_conflict(target, ref, behind, held)
    d = git(path, "diff", "--name-only", "-z", "--no-renames", head, tree, timeout=300)
    dirty = dirty_paths(path)
    if d.returncode != 0 or dirty is None:
        return outcome(target, "measure-failed", "could not list the merge's paths or the dirty paths")
    changed = [p for p in d.stdout.split("\0") if p]
    # A path the merge adds that already exists on disk is in its way even when ignored:
    # status never lists ignored files, and git overwrites them silently. Jobs write
    # ignored output under dirs main also tracks (PR #1195 review minor).
    a = git(path, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=A", head, tree)
    dirty += [p for p in a.stdout.split("\0") if p and os.path.lexists(os.path.join(path, p))]
    # Status collapses a directory only he has to `?? dir/`. That is not a hit on a file the merge
    # ADDS inside it: read as one of his, that file was never written (PR #1539 review).
    taken = set(dirty)
    hits = sorted(p for p in set(changed) if p in taken or any(q.startswith(p + "/") for q in dirty))
    plan, held, gates = plan_files(target, path, head, ref, tree, hits)
    if held:
        return outcome(target, "dirty-overlap",
                       f"{behind} behind {ref}, not merged: a directory or link sits where the merge "
                       f"writes a file: {', '.join(held[:8])}")
    if gates:
        say.append(f"levelled {', '.join(gates)}, which the rule gate had reverted")
    keep_copies(target, path, plan)

    def commit(t):
        return git_bytes(path, "commit-tree", t, "-p", head, "-p", ref, "-m",
                         f"Merge {ref} into {target.get('branch', 'main')} (checkout-follow)").decode().strip()
    # A dirty file the upstream stopped tracking takes a second step: git refuses to drop a path
    # whose file differs. So the checkout first moves to the same merge with that path still in
    # it, then the branch swaps to the real one.
    old = entries(path, head, list(plan))
    gone = {p: old[p] for p, row in plan.items() if row["entry"] is None and row["mine"] and p in old}
    final = commit(tree)
    move = {"head": head, "ref": ref, "behind": behind, "final": final, "gone": gone, "say": say,
            "did": "merged {} commits from {}", "refresh": [d["input"] for d in target.get("derived", [])
                        if {d["input"], *d["outputs"]} & {*changed, *plan}],
            "first": commit(edit_tree(path, tree, gone)) if gone else final, "files": plan}
    write_json(move_file(target), move)
    why = "the move stopped"
    try:
        set_index(path, {p: gone.get(p, row["entry"]) for p, row in plan.items()})
        r = git(path, "merge", "--ff-only", "-q", move["first"], timeout=300)
        why = " ".join((r.stderr or r.stdout).strip().splitlines()[:3]) or f"git merge exited {r.returncode}"
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        why = str(e)
    return land(target, path, move) or outcome(
        target, "refused", f"the move of {behind} commits was refused, no file changed: {why}")


def resume(target: dict, path: str) -> str:
    """Finish the move a stopped run left behind. "" when there is none, or it never moved."""
    move = read_json(move_file(target))
    if not move:
        return ""
    marker, busy = claim(target, path)
    if marker is None:
        return busy
    try:
        log(f"{target['name']}: finishing the move an earlier run left behind")
        return land(target, path, move)
    finally:
        release_marker(marker)


def land(target: dict, path: str, move: dict) -> str:
    """The second half of a move, from its record alone: every step can be done twice, and the
    record goes only when the last one is done. "" when the checkout never moved; then the index
    is as it was before."""
    files, gone, ref = move["files"], move["gone"], move["ref"]
    idx = index_entries(path, list(files))
    set_by_move = [p for p, row in files.items() if idx.get(p) == gone.get(p, row["entry"])]
    now = git(path, "rev-parse", "HEAD").stdout.strip()
    if all(git(path, "merge-base", "--is-ancestor", m, now).returncode for m in (move["first"], move["final"])):
        if now == move["head"]:
            set_index(path, {p: files[p]["index"] for p in set_by_move})
        else:
            # Somebody committed after the stop, and with it the merge's index entries. HEAD now
            # says the upstream's text, so only this note knows what his copy was made from.
            notes = read_notes(target)
            for p in set_by_move:
                notes.setdefault("kept", {}).setdefault(p, {"since": time.time(), "base": files[p]["base"]})
            write_notes(target, notes)
        move_file(target).unlink()
        return ""
    if now == move["first"] != move["final"]:  # with a commit on top, it is no longer ours to swap
        git_bytes(path, "update-ref", "-m", "checkout-follow: stop tracking what the upstream dropped",
                  "HEAD", move["final"], now)
    drop = [p for p in gone if idx.get(p) == gone[p]]
    set_index(path, {p: None for p in drop})
    notes, say, left = read_notes(target), list(move["say"]), {}
    kept = notes.setdefault("kept", {})
    outputs = {p for d in target.get("derived", []) for p in d["outputs"]}
    for p, row in files.items():
        try:
            state = land_file(target, path, p, row)
        except OSError as e:
            left[p] = row
            say.append(f"{p}: not written yet ({type(e).__name__})")
            continue
        if state == "kept":
            kept.setdefault(p, {"since": time.time(), "base": row["base"]})
            say.append(f"{p}: his copy kept, {ref} changed the same lines")
        else:
            kept.pop(p, None)
            say.append(f"{p}: " + ("generated, stays with its input here" if p in outputs and state != "theirs"
                                   else {"disk": "left as it is on disk", "both": "holds both sides' edits",
                                         "theirs": f"now {ref}'s, which has the edit made here"}[state]))
    stage = {p: files[p]["staged"] for p in set_by_move if p not in gone and files[p]["staged"] != "-"}
    set_index(path, stage)
    notes["conflict"] = {}
    due = notes.setdefault("refresh", {})
    for src in move["refresh"]:
        due.setdefault(src, 0)
    write_notes(target, notes)
    if left:
        write_json(move_file(target), dict(move, files=left, gone={}))
        return outcome(target, "unfinished", f"moved, but {len(left)} file(s) are not written yet, tried again "
                                             f"every run: {'; '.join(say)}"[:1500])
    move_file(target).unlink()
    run_refresh(target, path)
    after = count(path, f"HEAD..{ref}")
    return outcome(target, "ok" if after == 0 else "measure-failed",
                   "; ".join([f"{move['did'].format(move['behind'], ref)}, now {after} behind", *say]))


def land_file(target: dict, path: str, p: str, row: dict) -> str:
    """Write one planned file: "theirs", "both", "kept", or "disk" (nothing to decide)."""
    f = Path(path) / p
    theirs = show(path, row["entry"].split()[1]) if row["entry"] else None
    mine = show(path, row["mine"]) if row["mine"] else None
    for _ in range(3):
        now = _bytes(f)
        if now is None or theirs is None or mine is None:
            return "disk"
        want = show(path, row["want"]) if row["want"] else None
        if now not in (mine, want):
            if row["fixed"]:
                return "both"
            # Written since the plan was made: decided again, on what is there now.
            want = settle_file(target, p, show(path, row["base"]), now, theirs)
        elif want is None and row["fixed"]:
            return "both"
        if want is None:
            return "kept"
        mode = (0o755 if executable(row["entry"]) else 0o644) if row["mode"] else None
        if want == now or write_file(f, want, now, mode):
            return "theirs" if want == theirs else "both"
    return "kept"  # something writes it without a pause: that writer's copy stays


def run_refresh(target: dict, path: str) -> None:
    """Ask the generator, the one writer of its outputs, until it says it is done. It recomputes
    only when they no longer match their input. Run once and forgotten, one failure left the
    numbers of another corpus for good (PR #1539 review)."""
    for d in target.get("derived", []):
        notes = read_notes(target)
        last = notes.get("refresh", {}).get(d["input"])
        if last is None or time.time() - last < REFRESH_RETRY_S:
            continue
        notes["refresh"][d["input"]] = time.time()
        write_notes(target, notes)
        try:
            r = subprocess.run(d["refresh"], cwd=Path(path) / d.get("cwd", "."), env=_env(),
                               capture_output=True, text=True, timeout=300)
            rc, tail = r.returncode, " ".join((r.stdout + r.stderr).strip().splitlines()[-1:])
        except (OSError, subprocess.TimeoutExpired) as e:
            rc, tail = -1, type(e).__name__
        row = dict(target, name=f"{target['name']}-derived")
        if rc != 0:
            outcome(row, "refresh-failed", f"the generator for {', '.join(d['outputs'])} exited {rc}, tried "
                                           f"again every {REFRESH_RETRY_S // 60} minutes: {tail[:200]}")
            continue
        del notes["refresh"][d["input"]]
        write_notes(target, notes)
        if read_state(row["name"]).get("state") != "ok" and not notes["refresh"]:
            outcome(row, "ok", "the derived files are fresh")


def detach_follow(target: dict, path: str, ref: str, behind: int) -> str:
    """Move a DETACHED run checkout to `ref` (ASK-7157). The client-repo main runners at
    ~/projects/_runners/<repo>-main are `git worktree add --detach` trees of origin/main,
    created because the client repo's own checkout sits on a working branch. ASK-7149 memory
    notes point `held_by` at test files inside them, so a runner that does not follow origin
    makes the held_by link check old code.

    IT REFUSES, NEVER FORCES, the rule kipi-job-pinned.sh carries. The move is
    `checkout --detach`, never `reset --hard`, `-f` or `clean`, and only on a tree that is
    detached, has no tracked change and has no commit `ref` lacks. Anything else is skipped
    and logged, which is what the DoR asked for.

    The sparse set needs no code: measured 2026-12-16, `git checkout --detach` in a
    `--no-cone` sparse worktree left `sparse-checkout list` unchanged and never materialised
    a newly added directory. One client engagement's runner is sparse (that repo is ~2.8 GB).
    """
    cur = git(path, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
    if cur:
        # Something else put it on a branch and may own it now. Moving it would make this
        # script a second writer to a tree with another writer, which is the race the whole
        # one-owner-per-checkout policy exists to prevent.
        return outcome(target, "off-branch", f"HEAD is the branch {cur}, not detached; left alone")
    ahead = count(path, f"{ref}..HEAD")
    if ahead != 0:
        # `checkout --detach` would orphan those commits with only a reflog to find them by.
        return outcome(target, "diverged",
                       f"{behind} behind and {ahead} commit(s) {ref} lacks; a runner must have "
                       f"none, so it is left alone rather than detached off them")
    gitdir = Path(git(path, "rev-parse", "--absolute-git-dir").stdout.strip())
    ops = [m for m in GIT_OPS if (gitdir / m).exists()]
    if ops:
        return outcome(target, "busy", f"{', '.join(ops)} present; a git operation is in flight")
    dirt, ours, note = split_dirt(path, unexpected_dirt(path, target.get("allow_dirty", [])))
    if dirt:
        return outcome(target, "dirty",
                       f"{behind} behind {ref}, not moved: tracked changes, so something writes "
                       f"inside this run checkout: {', '.join(dirt[:8])}{note}")
    note = level(target, path, ours, ref)
    r = git(path, "checkout", "--detach", "-q", ref, timeout=300)
    if r.returncode != 0:
        unlevel(path, ours)
        why = " ".join((r.stderr or r.stdout).strip().splitlines()[:3])
        return outcome(target, "refused",
                       f"git checkout --detach of {behind} commits refused, tree untouched: {why}")
    after = count(path, f"HEAD..{ref}")
    return outcome(target, "ok" if after == 0 else "measure-failed",
                   f"fast-forwarded {behind} commits to {ref}, now {after} behind{note}")


# ---- one target ---------------------------------------------------------------------

def follow(target: dict, live_labels) -> str:
    name, path, mode = target["name"], target["path"], target.get("mode")
    if mode == "hold":
        return "hold"
    if not os.path.isdir(path):
        return outcome(target, "missing", "path does not exist")
    ref = upstream_ref(path, target.get("upstream", "origin/main"))
    if not ref:
        return outcome(target, "no-upstream", "the checked-out branch has no upstream")
    if mode in ("merge", "ff"):
        # First, and before the fetch: finishing a move and the generator need no network.
        unfinished = resume(target, path)
        if unfinished:
            return unfinished
        run_refresh(target, path)
    if not fetch(path, ref):
        return outcome(target, "fetch-failed", f"git fetch for {ref} failed or hung past {FETCH_S}s")
    if mode == "merge" or (mode == "ff" and read_notes(target)):
        report_kept(dict(target, upstream=ref), path)
    hs = heads(path, ref)
    if not hs:
        return outcome(target, "measure-failed", f"could not rev-parse HEAD and {ref}")
    if hs[0] == hs[1]:
        return outcome(target, "ok", f"at {ref} {hs[1][:8]}")
    behind = count(path, f"HEAD..{ref}")
    if mode == "merge" and target.get("upstream") == "@{u}":
        # The default row follows whatever branch is checked out, so its own branch is the one its
        # upstream names. A branch that tracks another one (cut from main) is somebody's work.
        target = dict(target, branch=ref.split("/", 1)[-1])
        if behind > 0 and rewritten(path, ref):
            return outcome(target, "rewritten", f"{ref} was force-moved after this checkout took it; not merged")
    if behind > 0 and target.get("hold_unlanded"):
        lacks = unlanded(path, hs[0], ref)
        if lacks:
            return outcome(target, "unlanded", f"not merged: {ref} holds shared files that kipi-system's "
                                               f"main never had: {', '.join(lacks)}")
    if behind == 0:
        stopped = put_back(target, path, hs[0], ref) if mode == "merge" else ""
        return stopped or outcome(target, "ok", f"0 behind {ref} (ahead only)")
    if behind < 0:
        return outcome(target, "measure-failed", f"could not count HEAD..{ref}")

    if mode == "delegate":
        # ONCE PER UPSTREAM SHA, then at most hourly. The owner pages its own failures and
        # runner-update reads its Notion brake per run; re-running it every tick while it
        # refuses would repeat both 12 times an hour (self-review before PR, ASK-7062).
        memo_f = STATE_DIR / f"{name}.delegate.json"
        try:
            memo = json.loads(memo_f.read_text())
        except (OSError, ValueError):
            memo = {}
        if memo.get("sha") == hs[1] and time.time() - memo.get("at", 0) < DELEGATE_RETRY_S:
            return "delegated"
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        memo_f.write_text(json.dumps({"sha": hs[1], "at": time.time()}))
        cmd = [expand(a, path) for a in target.get("command", [])]
        env = _env({k: expand(v, path) for k, v in target.get("env", {}).items()})
        try:
            r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=DELEGATE_S)
            rc, tail = r.returncode, (r.stdout + r.stderr).strip().splitlines()[-1:]
        except (OSError, subprocess.TimeoutExpired) as e:
            rc, tail = -1, [str(e)]
        after = count(path, f"HEAD..{ref}")
        # The owner pages its own failures; recording here keeps the log honest.
        log(f"{name}: delegated ({behind} behind {ref}): {' '.join(cmd)} -> rc {rc}, now {after} behind. {' '.join(tail)}")
        return "delegated"

    if mode == "merge":
        return merge_follow(target, path, ref, behind)

    if mode == "detach":
        return detach_follow(target, path, ref, behind)

    if mode != "ff":
        return outcome(target, "bad-policy", f"unknown mode {mode!r}")

    branch = target.get("branch")
    if branch:
        cur = git(path, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
        if cur != branch:
            return outcome(target, "off-branch", f"HEAD is {cur or 'detached'}, not {branch}; left alone")
    ahead = count(path, f"{ref}..HEAD")
    if ahead != 0:
        return outcome(target, "diverged",
                       f"{behind} behind and {ahead} local commits {ref} lacks; --ff-only cannot move it")
    gitdir = Path(git(path, "rev-parse", "--absolute-git-dir").stdout.strip())
    ops = [m for m in GIT_OPS if (gitdir / m).exists()]
    if ops:
        return outcome(target, "busy", f"{', '.join(ops)} present; a git operation is in flight")
    running = [l for l in busy_labels(target) if l in live_labels()]
    if running:
        # Moving the tree under a running bash script makes it execute a mix of two
        # versions (kipi-job-pinned.sh's { } block exists for the same reason).
        return outcome(target, "busy", f"{', '.join(running)} running from this tree")
    if marker_live(path):
        return outcome(target, "busy", "kipi-update.sh's run marker is held")
    ours = []
    if target.get("clean_required"):
        kept = read_notes(target).get("kept", {})  # paged on its own row; it holds only itself
        dirt, ours, note = split_dirt(path, [p for p in unexpected_dirt(path, target.get("allow_dirty", []))
                                             if p not in kept])
        if dirt:
            return outcome(target, "dirty",
                           f"{behind} behind {ref}, not moved: tracked changes outside allow_dirty, "
                           f"so something writes inside this run checkout: {', '.join(dirt[:8])}{note}")
    helper = target.get("hold_helper")
    if helper and (Path(path) / helper).is_file():
        h = subprocess.run([sys.executable, str(Path(path) / helper), "--repo", path],
                           env=_env(), capture_output=True, text=True, timeout=120)
        for line in h.stdout.splitlines():
            log(f"{name}: {line}")
    rel = target.get("carry_rows")
    carry = None
    if (rel and git(path, "diff", "--quiet", "HEAD", "--", rel).returncode == 1
            and git(path, "diff", "--quiet", "HEAD", ref, "--", rel).returncode == 1):
        carry = carried_rows(path, ref, rel)
    after_move = None
    plan, blocked, _ = plan_files(target, path, hs[0], ref, ref, in_the_way(target, path, ref))
    if blocked:
        return outcome(target, "dirty-overlap", f"{behind} behind {ref}, not moved: a directory or link sits "
                       f"where it writes a file: {', '.join(blocked[:8])}")
    # After hold_helper: it puts back any file whose bytes already equal the target's.
    note = level(target, path, ours, ref)
    try:
        if carry:
            keep_copy(target, rel, carry[0])
            after_move = carry[0]  # until the move lands, what goes back is the local file
            git(path, "checkout", "-q", "HEAD", "--", rel)
        if plan:
            keep_copies(target, path, plan)
            move = {"head": hs[0], "ref": ref, "behind": behind, "first": hs[1], "final": hs[1], "gone": {},
                    "did": "fast-forwarded {} commits to {}", "say": [], "refresh": [], "files": plan}
            write_json(move_file(target), move)
            set_index(path, {p: row["entry"] for p, row in plan.items()})
        r = git(path, "merge", "--ff-only", "-q", ref, timeout=300)
        if carry and r.returncode == 0:
            after_move = carry[1]
            note += f"; carried {carry[2]} machine-local row(s) of {rel} over the move"
    finally:
        if after_move is not None:
            tmp = Path(path) / (rel + ".follow-tmp")
            tmp.write_bytes(after_move)
            os.replace(tmp, Path(path) / rel)
    if plan:
        move["say"] = [note[2:]] if note else []
        landed = land(target, path, move)
        if landed:
            return landed
    if r.returncode != 0:
        unlevel(path, ours)
        why = " ".join((r.stderr or r.stdout).strip().splitlines()[:3])
        return outcome(target, "refused", f"git merge --ff-only of {behind} commits refused: {why}")
    after = count(path, f"HEAD..{ref}")
    return outcome(target, "ok" if after == 0 else "measure-failed",
                   f"fast-forwarded {behind} commits to {ref}, now {after} behind{note}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", action="append", help="follow only these target names")
    a = ap.parse_args(argv)
    try:
        policy = json.loads(POLICY.read_text())
        registry = json.loads(registry_path().read_text())
    except (OSError, ValueError) as e:
        log(f"cannot read the policy or registry: {e}; nothing measured")
        return 2
    targets, uncovered = load_targets(policy, registry)
    for n in uncovered:
        outcome({"name": f"no-decision-{n}", "path": n, "page": True}, "no-decision",
                f"{n} is in instance-registry.json with no row in checkout-follow.json, so nothing follows it")
    cache = {}

    def live():
        if "v" not in cache:
            cache["v"] = running_labels()
        return cache["v"]

    tally = {}
    for t in targets:
        if a.only and t["name"] not in a.only:
            continue
        try:
            s = follow(t, live)
        except Exception as e:  # one broken checkout never stops the rest
            s = outcome(t, "error", f"{type(e).__name__}: {e}")
        tally[s] = tally.get(s, 0) + 1
        for side in SIDE_ROWS:  # a kept file or a failed generator is not "ok" on this line
            s = read_state(t["name"] + side).get("state", "ok")
            if s != "ok":
                tally[s] = tally.get(s, 0) + 1
    # C09 in problem-classes.json reads this line and counts every word it does not list as the
    # problem being back. A new state is decided there too (PR #1600 was refused for one).
    log("tick: " + ", ".join(f"{k} {v}" for k, v in sorted(tally.items())))
    # Opt-in from the policy file, never from a default: a test's fixture policy has
    # no key, so no test of this job can reach the real `claude plugin` install.
    if not a.only and policy.get("plugin_follow") is True:
        plugin_follow()
    return 0


PLUGIN_FOLLOW = os.environ.get("KIPI_PLUGIN_FOLLOW", str(HERE / "plugin-follow.py"))
PLUGIN_FOLLOW_S = int(os.environ.get("KIPI_PLUGIN_FOLLOW_S", "900"))


def plugin_follow() -> None:
    """ASK-7106: after the checkouts move, bring the installed kipi plugins up to main.
    A subprocess with its own deadline, so a hung `claude plugin` never stops the next
    tick's checkout moves. Logged here, never fatal: the job's exit code is the moves'."""
    if PLUGIN_FOLLOW in ("", "0") or not os.path.isfile(PLUGIN_FOLLOW):
        return
    try:
        r = subprocess.run([sys.executable, PLUGIN_FOLLOW], capture_output=True, text=True,
                           timeout=PLUGIN_FOLLOW_S, env=_env())
        for line in (r.stdout + r.stderr).strip().splitlines():
            print(line, flush=True)
        if r.returncode != 0:
            log(f"plugin-follow exited {r.returncode}")
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"plugin-follow did not finish: {type(e).__name__}")


if __name__ == "__main__":
    sys.exit(main())
