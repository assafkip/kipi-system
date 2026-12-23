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
  ff        this script moves it, --ff-only, never a merge.
  merge     this script merges the upstream into local main, which is ahead by design
            (auto-commit state). A dirty or staged file holds only itself, never the merge;
            a committed conflict holds SETTLE_S at most. Never a push, rebase or abort.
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
import glob
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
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
# A committed conflict nobody resolved in this time is settled HERE, by this script, with the
# upstream's file; a file kept back this long is paged with the PR that would end it (ASK-7953).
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


def outcome(target: dict, state: str, detail: str) -> str:
    """Record `state`; page on a change into a non-ok state, once. Returns the state kept."""
    name = target["name"]
    prev = read_state(name)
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
    if not (state == prev.get("state") and state not in ("ok", "busy", "busy-stuck")):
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
            and (state not in paged or time.time() - said_at.get(state, 0) >= RESAY_S)):
        # A repeat carries the text of the first page: a new one would open a second ticket
        # and the recovery below would close only one of them.
        msg = paged_msgs.get(state) or f"checkout-follow {state} for {name} ({target['path']}): {detail}"
        try:
            rc = subprocess.run(["bash", NOTIFY, msg], capture_output=True, timeout=120).returncode
        except (OSError, subprocess.TimeoutExpired):
            rc = 1
        if rc != 0:
            log(f"{name}: page failed (rc {rc}); state kept at {prev.get('state')} so the next tick pages again")
            return prev.get("state", "ok")
        if state not in paged:
            paged.append(state)
        paged_msgs[state] = msg
        said_at[state] = time.time()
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
    merge would add is in its way too). Untracked dirs come collapsed, ending in '/'."""
    r = git(path, "status", "--porcelain", "-z", "--no-renames", timeout=300)
    if r.returncode != 0:
        return None
    return [e[3:] for e in r.stdout.split("\0") if len(e) > 3]


def overlap(changed: list[str], dirty: list[str]) -> list[str]:
    """Merge-changed paths that touch a dirty path: equal, inside a dirty dir, or a path the
    merge turns into a file where the live tree has files under it."""
    hits = []
    for p in changed:
        for d in dirty:
            if p == d or (d.endswith("/") and p.startswith(d)) or d.startswith(p + "/"):
                hits.append(p)
                break
    return hits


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
    f = d / f"{target['name']}-{hashlib.sha256(data).hexdigest()[:12]}-{rel.replace('/', '_')}"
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
# here was all or nothing. One RCA whose two copies differed by a final newline held 147
# commits, and so did one staged file whose edit was already on main. Now each file is decided
# by itself. His copy is never replaced by a version that lacks his edit, and the commits that
# do not touch it move.

def show(path: str, spec: str) -> bytes | None:
    r = subprocess.run(["git", "-C", str(path), "cat-file", "blob", spec], env=_env(),
                       capture_output=True, timeout=60)
    return r.stdout if r.returncode == 0 else None


def entries(path: str, ref: str, rels: list[str]) -> dict[str, str]:
    """rel -> "mode blob" at ref."""
    out = {}
    for i in range(0, len(rels), 200):
        r = git(path, "--literal-pathspecs", "ls-tree", "-z", ref, "--", *rels[i:i + 200])
        if r.returncode != 0:
            raise RuntimeError(f"git ls-tree {ref}: {r.stderr.strip()[:200]}")
        for row in filter(None, r.stdout.split("\0")):
            meta, rel = row.split("\t", 1)
            mode, kind, blob = meta.split()
            if kind == "blob":
                out[rel] = f"{mode} {blob}"
    return out


def has_edit(base: bytes | None, edited: bytes, other: bytes) -> bool:
    """Does `other` already carry the edit base -> edited? Every line it added is added there
    too, and every line it removed is gone there too."""
    b, e, o = (Counter((x or b"").splitlines()) for x in (base, edited, other))
    return not ((e - b) - (o - b)) and not ((b - e) - (b - o))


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
    out = []
    for k in list(t) + [k for k in m if k not in t]:
        was, his, new = b.get(k), m.get(k), t.get(k)
        if his != new and was not in (his, new):
            return None
        pick = new if his == was else his
        if pick is not None:
            out.append(pick)
    return b"".join(line + b"\n" for line in out)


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
    """What the working file should hold after the move, or None: keep his copy as it is."""
    if has_edit(base, mine, theirs):
        return theirs
    if has_edit(base, theirs, mine):
        return mine
    key = target.get("row_keys", {}).get(rel)
    if key:
        return merge_rows(base, mine, theirs, key)
    return merge_lines(base, mine, theirs) if base is not None else None


def notes_file(target: dict) -> Path:
    return STATE_DIR / f"{target['name']}.files.json"


def read_notes(target: dict) -> dict:
    """{"conflict": {path: first seen}, "kept": {path: {"since", "base"}}}"""
    try:
        return json.loads(notes_file(target).read_text())
    except (OSError, ValueError):
        return {}


def write_notes(target: dict, notes: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = notes_file(target).with_suffix(".tmp")
    tmp.write_text(json.dumps(notes))
    os.replace(tmp, notes_file(target))


def report_kept(target: dict, path: str) -> None:
    """A file kept back holds no commit, but it is old text for as long as it stays. Past
    SETTLE_S it is one ticket a builder can do: a PR that puts his lines on the upstream.
    When that merges, has_edit() is true and the next tick takes the upstream's file."""
    notes = read_notes(target)
    kept = {p: k for p, k in notes.get("kept", {}).items()
            if git(path, "--literal-pathspecs", "diff", "--quiet", "HEAD", "--", p).returncode == 1}
    if kept != notes.get("kept", {}):
        write_notes(target, dict(notes, kept=kept))
    old = sorted(p for p, k in kept.items() if time.time() - k["since"] >= SETTLE_S)
    row = dict(target, name=f"{target['name']}-kept")
    up = target["upstream"]
    if old:
        outcome(row, "kept", f"{len(old)} file(s) here hold edits on lines {up} also changed: "
                f"{', '.join(old[:8])}. To do: open a PR on that repo that adds to {up} the lines of his "
                f"that `git -C {path} diff HEAD -- <file>` shows. checkout-follow.py then takes the "
                "merged file here by itself")
    elif read_state(row["name"]).get("state") != "ok":
        outcome(row, "ok", "no file is kept back")


def skeletons_own(p: str, entry: str) -> bool:
    try:
        return _load("skeleton_bytes").is_skeletons(
            os.environ.get("KIPI_CHECKOUT_FOLLOW_SKELETON", str(TREE)), p, entry)
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        return False  # could not look is not "it is the skeleton's"


def put_entry(run, p: str, entry: str | None) -> None:
    if entry:
        mode, blob = entry.split()
        run("update-index", "--add", "--cacheinfo", f"{mode},{blob},{p}")
    else:
        run("update-index", "--force-remove", "--", p)


def edit_tree(path: str, tree: str, take: dict[str, str | None]) -> str:
    """`tree` with each path set to its entry (None removes it), through a throwaway index."""
    with tempfile.TemporaryDirectory() as d:
        def idx(*args):
            r = subprocess.run(["git", "-C", path, *args], env=_env({"GIT_INDEX_FILE": f"{d}/index"}),
                               capture_output=True, text=True, timeout=300)
            if r.returncode != 0:
                raise RuntimeError(f"git {args[0]}: {r.stderr.strip()[:200]}")
            return r.stdout.strip()
        idx("read-tree", tree)
        for p, entry in take.items():
            put_entry(idx, p, entry)
        return idx("write-tree")


def merged_tree(target: dict, path: str, ref: str) -> tuple[str | None, list[str], list[str], str]:
    """(tree, conflicts that hold, notes for the log, error). Writes objects only.

    A conflicted path takes ONE side's whole file, never a mix:
      * the upstream already has the local edit    -> the upstream's
      * the local bytes are the skeleton's own     -> local (kipi-update.sh writes it here;
        origin keeps the worker's edit, and the next sync writes the skeleton's here anyway)
      * a session document (SESSION_DOCS)          -> local
      * anything else holds and pages until SETTLE_S, then the upstream's: code has one
        writer, a PR on origin. The local version stays in this checkout's history and in
        `levelled`."""
    mt = git(path, *ledger_attrs(), "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z",
             "HEAD", ref, timeout=300)
    fields = [f for f in mt.stdout.split("\0") if f]
    if mt.returncode not in (0, 1) or not fields:
        return None, [], [], f"git merge-tree exited {mt.returncode}: {(mt.stderr or '').strip()[:200]}"
    tree, paths = fields[0], sorted(set(fields[1:])) if mt.returncode == 1 else []
    notes = read_notes(target)
    seen = {p: notes.get("conflict", {}).get(p, time.time()) for p in paths}
    if seen != notes.get("conflict", {}):
        write_notes(target, dict(notes, conflict=seen))
    if not paths:
        return tree, [], [], ""
    base = git(path, "merge-base", "HEAD", ref).stdout.strip()
    ours, theirs = entries(path, "HEAD", paths), entries(path, ref, paths)
    take, hold, say = {}, [], []
    for p in paths:
        o, t = ours.get(p), theirs.get(p)
        mine = show(path, f"HEAD:{p}") if o else None
        new = show(path, f"{ref}:{p}") if t else None
        if mine is not None and new is not None and has_edit(show(path, f"{base}:{p}"), mine, new):
            take[p] = t
            say.append(f"{p}: {ref} already has the local edit")
        elif o and skeletons_own(p, o):
            take[p] = o
            say.append(f"kept the skeleton's version here of {p}")
        elif o and p.startswith(SESSION_DOCS):
            take[p] = o
            say.append(f"kept the local session document {p}")
        elif (o or t) and time.time() - seen[p] >= SETTLE_S:
            take[p] = t
            where = f" (local copy in {keep_copy(target, p, mine)})" if mine is not None else ""
            say.append(f"{p}: held past {SETTLE_S // 3600}h, took {ref}'s version{where}")
        else:
            hold.append(p)
    if hold:
        return None, hold, [], ""
    return edit_tree(path, tree, take), [], say, ""


def plan_files(target: dict, path: str, tree: str, hits: list[str]) -> tuple[dict, list[str], list[str]]:
    """({path: (his bytes, bytes to write or None, tree entry)}, paths that still hold, the
    rule gate's own reverts).
    Reads only. None to write means the file on disk stays exactly as it is."""
    kept = read_notes(target).get("kept", {})
    new = entries(path, tree, hits)
    plan, hold, gates = {}, [], [p for p in hits if is_gate_revert(path, p)]
    for p in hits:
        f = Path(path) / p
        mine = _bytes(f)
        if f.is_symlink() or f.is_dir() or (mine is None and f.exists()) \
                or new.get(p, "100644").split()[0] not in ("100644", "100755"):
            hold.append(p)  # a directory or a link where the other side has a file
            continue
        theirs = show(path, f"{tree}:{p}") if p in new else None
        if mine is None or theirs is None:
            # He deleted it, or the upstream stopped tracking a file something here still
            # writes (feed.xml, 2026-12-15). What is on disk stays as it is.
            plan[p] = (mine, None, new.get(p))
            continue
        # The base of a kept file is the one it had when it was first kept: HEAD has moved past
        # it since, and against HEAD his copy would read as a revert of the upstream's edit.
        base = show(path, kept[p]["base"] if p in kept else f"HEAD:{p}")
        want = theirs if p in gates else settle_file(target, p, base, mine, theirs)
        plan[p] = (mine, want if want != mine else None, new[p])
    # A generated file follows its input, never a merge of two runs' numbers.
    for d in target.get("derived", []):
        src = d["input"]
        upstreams = show(path, f"{tree}:{src}")
        if src in plan:
            final = plan[src][1] if plan[src][1] is not None else plan[src][0]
        else:
            final = _bytes(Path(path) / src)
            if final == show(path, f"HEAD:{src}"):
                final = upstreams  # clean here, so the move writes the upstream's
        for p in d["outputs"]:
            if p in plan and plan[p][0] is not None and p in new:
                theirs = show(path, f"{tree}:{p}")
                take = final == upstreams and theirs != plan[p][0]
                plan[p] = (plan[p][0], theirs if take else None, new[p])
    return plan, hold, gates


def write_file(f: Path, data: bytes, expect: bytes) -> bool:
    """Replace f only while it still holds the bytes that were decided on."""
    tmp = f.with_name(f.name + ".follow-tmp")
    tmp.write_bytes(data)
    shutil.copymode(f, tmp)
    if _bytes(f) != expect:
        tmp.unlink()
        return False
    os.replace(tmp, f)
    return True


def move_to(target: dict, path: str, head: str, ref: str, tree: str, plan: dict) -> str:
    """Commit the merge and fast-forward to it with every planned path's index entry already the
    target's, so git leaves the file on disk alone. "" when it moved, else why not, with the
    index put back.

    A dirty file the upstream stopped tracking takes a second step: git refuses to drop a path
    whose file differs. So the checkout first moves to the same merge with that path still in
    it, then the branch swaps to the real one. A stop in between leaves a valid merge."""
    def index(*args):
        r = git(path, *args)
        if r.returncode != 0:
            raise RuntimeError(f"git {args[0]}: {r.stderr.strip()[:200]}")
        return r.stdout.strip()

    def commit(t):
        branch = target.get("branch", "main")
        return index("commit-tree", t, "-p", head, "-p", ref, "-m",
                     f"Merge {ref} into {branch} (checkout-follow)")

    tracked = entries(path, head, list(plan))
    gone = {p: tracked[p] for p, (mine, _w, entry) in plan.items()
            if entry is None and mine is not None and p in tracked}
    before = {}
    for p, (mine, _want, _entry) in plan.items():
        row = git(path, "--literal-pathspecs", "ls-files", "-s", "-z", "--", p).stdout.split("\0")[0]
        before[p] = " ".join(row.split("\t")[0].split()[:2]) if row else None
        if mine is not None:
            keep_copy(target, p, mine)
        staged = show(path, before[p].split()[1]) if before[p] else None
        if staged is not None and staged != show(path, f"{head}:{p}"):
            keep_copy(target, p, staged)  # a staged version can differ from the file on disk
    final = first = ""
    try:
        final = first = commit(tree)
        if gone:
            first = commit(edit_tree(path, tree, gone))
        for p, (_mine, _want, entry) in plan.items():
            put_entry(index, p, gone.get(p, entry))
        r = git(path, "merge", "--ff-only", "-q", first, timeout=300)
        why = " ".join((r.stderr or r.stdout).strip().splitlines()[:3]) or f"git merge exited {r.returncode}"
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        why = str(e)
    if not first or git(path, "rev-parse", "HEAD").stdout.strip() != first:
        for p, entry in before.items():
            put_entry(index, p, entry)
        return why
    if gone:
        index("update-ref", "-m", "checkout-follow: stop tracking what the upstream dropped", "HEAD", final, first)
        for p in gone:
            put_entry(index, p, None)
    return ""


def merge_follow(target: dict, path: str, ref: str, behind: int) -> str:
    """Merge `ref` into local main. Replaces follow_main.sh (ASK-7062 step 6).

    The merge commit is built in the object store and the checkout FAST-FORWARDS to it. That is
    what lets a dirty or staged file stay where it is: a true `git merge` refuses on any staged
    path, while a fast-forward leaves alone a path whose index entry already is the target's.
    So no edit is ever stashed or taken off the disk, and a job writing its file mid-move keeps
    its write."""
    branch = target.get("branch", "main")
    cur = git(path, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
    if cur != branch:
        return outcome(target, "off-branch", f"HEAD is {cur or 'detached'}, not {branch}; left alone")
    gitdir = Path(git(path, "rev-parse", "--absolute-git-dir").stdout.strip())
    ops = [m for m in GIT_OPS if (gitdir / m).exists()]
    if ops:
        return outcome(target, "busy", f"{', '.join(ops)} present; a git operation is in flight")
    if marker_live(path):
        return outcome(target, "busy", "kipi-update.sh's run marker is held")
    if hook_running(path):
        return outcome(target, "busy", "auto-commit.py is running in this tree")
    head = git(path, "rev-parse", "HEAD").stdout.strip()
    tree, held, say, err = merged_tree(target, path, ref)
    if err:
        return outcome(target, "measure-failed", err)
    if held:
        return outcome(target, "conflict",
                       f"{behind} behind {ref}, not merged: local commits conflict with it in "
                       f"{len(held)} path(s): {', '.join(held[:8])}. Next: checkout-follow.py takes "
                       f"{ref}'s version {SETTLE_S // 3600}h after it first saw the conflict and keeps "
                       "a copy of the local one")
    d = git(path, "diff", "--name-only", "-z", "--no-renames", "HEAD", tree, timeout=300)
    dirty = dirty_paths(path)
    if d.returncode != 0 or dirty is None:
        return outcome(target, "measure-failed", "could not list the merge's paths or the dirty paths")
    changed = [p for p in d.stdout.split("\0") if p]
    # A path the merge adds that already exists on disk is in its way even when ignored:
    # status never lists ignored files, and git overwrites them silently. Jobs write
    # ignored output under dirs main also tracks (PR #1195 review minor).
    a = git(path, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=A", "HEAD", tree)
    dirty += [p for p in a.stdout.split("\0") if p and os.path.lexists(os.path.join(path, p))]
    plan, held, gates = plan_files(target, path, tree, sorted(set(overlap(changed, dirty))))
    if held:
        return outcome(target, "dirty-overlap",
                       f"{behind} behind {ref}, not merged: a directory or link sits where the merge "
                       f"writes a file: {', '.join(held[:8])}")
    marker = take_marker(path)
    if marker is None:
        return outcome(target, "busy", "kipi-update.sh's run marker was taken at the same moment")
    try:
        why = move_to(target, path, head, ref, tree, plan)
        if why:
            return outcome(target, "refused",
                           f"the move of {behind} commits was refused, no file changed: {why}")
        if gates:
            say.append(f"levelled {', '.join(gates)}, which the rule gate had reverted")
        say += land_files(target, path, ref, head, tree, plan)
        say += refresh_derived(target, path, plan)
    finally:
        release_marker(marker)
    after = count(path, f"HEAD..{ref}")
    return outcome(target, "ok" if after == 0 else "measure-failed",
                   "; ".join([f"merged {behind} commits from {ref}, now {after} behind", *say]))


def land_files(target: dict, path: str, ref: str, head: str, tree: str, plan: dict) -> list[str]:
    """Write the planned files and record which of his copies are kept back."""
    notes, say = read_notes(target), []
    kept = notes.get("kept", {})
    for p, (mine, want, entry) in plan.items():
        if want is not None and not write_file(Path(path) / p, want, mine):
            want = None  # written during the move: that write is newer than this decision
        now = want if want is not None else mine
        theirs = show(path, f"{tree}:{p}") if entry else None
        if mine is None or theirs is None:
            kept.pop(p, None)
            say.append(f"{p}: left as it is on disk")
        elif now == theirs:
            kept.pop(p, None)
            say.append(f"{p}: now {ref}'s, which has the edit made here")
        elif any(p in d["outputs"] for d in target.get("derived", [])):
            kept.pop(p, None)
            say.append(f"{p}: generated, stays with its input here")
        else:
            base = kept[p]["base"] if p in kept else f"{head}:{p}"
            if want is not None or has_edit(show(path, base), theirs, now):
                kept.pop(p, None)
                say.append(f"{p}: holds both sides' edits")
            else:
                kept.setdefault(p, {"since": time.time(), "base": base})
                say.append(f"{p}: his copy kept, {ref} changed the same lines")
    write_notes(target, dict(notes, kept=kept, conflict={}))
    return say


def refresh_derived(target: dict, path: str, plan: dict) -> list[str]:
    """Ask the generator, the one writer of its outputs, once its files were touched. It
    recomputes only when they no longer match their input."""
    say = []
    for d in target.get("derived", []):
        if not any(p in plan for p in (d["input"], *d["outputs"])):
            continue
        try:
            r = subprocess.run(d["refresh"], cwd=Path(path) / d.get("cwd", "."), env=_env(),
                               capture_output=True, text=True, timeout=300)
            rc, tail = r.returncode, " ".join((r.stdout + r.stderr).strip().splitlines()[-1:])
        except (OSError, subprocess.TimeoutExpired) as e:
            rc, tail = -1, type(e).__name__
        row = dict(target, name=f"{target['name']}-derived")
        if rc != 0:
            outcome(row, "refresh-failed", f"the generator for {', '.join(d['outputs'])} exited {rc}: "
                                           f"{tail[:200]}")
            say.append(f"the generator for {d['input']}'s derived files FAILED")
        elif read_state(row["name"]).get("state") != "ok":
            outcome(row, "ok", "the derived files are fresh")
    return say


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
    if not fetch(path, ref):
        return outcome(target, "fetch-failed", f"git fetch for {ref} failed or hung past {FETCH_S}s")
    if mode == "merge":
        report_kept(dict(target, upstream=ref), path)
    hs = heads(path, ref)
    if not hs:
        return outcome(target, "measure-failed", f"could not rev-parse HEAD and {ref}")
    if hs[0] == hs[1]:
        return outcome(target, "ok", f"at {ref} {hs[1][:8]}")
    behind = count(path, f"HEAD..{ref}")
    if behind == 0:
        return outcome(target, "ok", f"0 behind {ref} (ahead only)")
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
        dirt, ours, note = split_dirt(path, unexpected_dirt(path, target.get("allow_dirty", [])))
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
    # After hold_helper: it puts back any file whose bytes already equal the target's.
    note = level(target, path, ours, ref)
    try:
        if carry:
            keep_copy(target, rel, carry[0])
            after_move = carry[0]  # until the move lands, what goes back is the local file
            git(path, "checkout", "-q", "HEAD", "--", rel)
        r = git(path, "merge", "--ff-only", "-q", ref, timeout=300)
        if carry and r.returncode == 0:
            after_move = carry[1]
            note += f"; carried {carry[2]} machine-local row(s) of {rel} over the move"
    finally:
        if after_move is not None:
            tmp = Path(path) / (rel + ".follow-tmp")
            tmp.write_bytes(after_move)
            os.replace(tmp, Path(path) / rel)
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
