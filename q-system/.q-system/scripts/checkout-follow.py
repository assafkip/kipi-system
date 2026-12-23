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
            (auto-commit state). Only after `git merge-tree` says clean and no merge-changed
            path is dirty; else it holds and pages once. Never a push, rebase or abort.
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
import subprocess
import sys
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
    r = git(path, "status", "--porcelain", "-z", "--no-renames")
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


def skeleton_keep_args(path: str, paths: list[str]) -> list[str]:
    """Merge flags that keep this checkout's file on each conflicted path, or [] to hold.

    The scar (ASK-7575). Two files held consulting's checkout from 2026-12-21:
    luar_env_backend.py and linear-worker.sh. Both local versions were the skeleton's own
    bytes, written there by kipi-update.sh. A worker had edited the same two files on
    origin/main. Keeping the local file loses nothing: the tree is unchanged on that path,
    origin keeps its edit, and the next sync writes the skeleton's version here anyway.
    ALL OR NOTHING: one conflicted path with content the skeleton never held is somebody's
    work, so the merge holds as before. The whole file is kept, never a mix of both sides."""
    sb = _load("skeleton_bytes")
    skeleton = os.environ.get("KIPI_CHECKOUT_FOLLOW_SKELETON", str(TREE))
    try:
        here = sb.blobs_at(path, "HEAD")
        if not all(p in here and sb.is_skeletons(skeleton, p, here[p]) for p in paths):
            return []
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        return []  # could not look is not "it is the skeleton's"
    if any(c in p for p in paths for c in "*?[]\\\" \n\t!#"):
        return []  # an attributes line is a pattern; a name it could misread holds
    base = [a for a in ledger_attrs() if a.startswith("core.attributesFile=")]
    text = Path(base[0].split("=", 1)[1]).read_text() if base else ""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    f = STATE_DIR / "keep-skeleton.gitattributes"
    f.write_text(text.rstrip("\n") + "\n" + "".join(f"/{p} merge=kipi-keep\n" for p in paths))
    return ["-c", f"core.attributesFile={f}", "-c", "merge.kipi-keep.driver=true"]


def merge_follow(target: dict, path: str, ref: str, behind: int) -> str:
    """Merge `ref` into local main, or hold and page once. Replaces follow_main.sh (ASK-7062
    step 6). Its per-file merge around dirty files (follow_main_dirty.py) is gone on
    purpose: any overlap holds, and git keeps every uncommitted edit, so nothing is lost
    and nothing is resolved by a script."""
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
    # Preflight with no write to the tree or index: merge-tree computes the merge in the
    # object store only. A conflict here is a committed conflict, so no move.
    # The same attributes for the preflight and the merge, or the preflight answers for a
    # different merge than the one that runs.
    attrs = ledger_attrs()
    mt = git(path, *attrs, "merge-tree", "--write-tree", "--name-only", "--no-messages", "HEAD", ref,
             timeout=300)
    lines = mt.stdout.splitlines()
    kept = sorted(set(lines[1:])) if mt.returncode == 1 else []
    keep = skeleton_keep_args(path, kept) if kept else []
    if keep:
        attrs = keep
        mt = git(path, *attrs, "merge-tree", "--write-tree", "--name-only", "--no-messages", "HEAD", ref,
                 timeout=300)
        lines = mt.stdout.splitlines()
    if mt.returncode == 1:
        paths = sorted(set(lines[1:]))
        return outcome(target, "conflict",
                       f"{behind} behind {ref}, not merged: local commits conflict with it in "
                       f"{len(paths)} path(s): {', '.join(paths[:8])}")
    if mt.returncode != 0 or not lines:
        return outcome(target, "measure-failed",
                       f"git merge-tree exited {mt.returncode}: {(mt.stderr or '').strip()[:200]}")
    d = git(path, "diff", "--name-only", "-z", "--no-renames", "HEAD", lines[0])
    dirty = dirty_paths(path)
    if d.returncode != 0 or dirty is None:
        return outcome(target, "measure-failed", "could not list the merge's paths or the dirty paths")
    changed = [p for p in d.stdout.split("\0") if p]
    # git merge refuses on ANY staged path, touched or not, so the overlap check never got
    # to decide and the row paged a bare `refused` (PR #1195 review minor).
    st = git(path, "diff", "--cached", "--name-only", "-z", "HEAD")
    staged = [p for p in st.stdout.split("\0") if p]
    if st.returncode != 0 or staged:
        return outcome(target, "staged",
                       f"{behind} behind {ref}, not merged: the index has staged changes git merge "
                       f"refuses on: {', '.join(sorted(staged)[:8]) or 'git diff --cached failed'}")
    # A path the merge adds that already exists on disk is in its way even when ignored:
    # status never lists ignored files, and git overwrites them silently. Jobs write
    # ignored output under dirs main also tracks (PR #1195 review minor).
    a = git(path, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=A", "HEAD", lines[0])
    dirty += [p for p in a.stdout.split("\0") if p and os.path.lexists(os.path.join(path, p))]
    # A path main deletes is in `changed` (diff lists D). Dirty here means a live job still
    # writes it: the old UNTRACK_KEEPS_LOCAL case, now a hold, never an untrack-in-place.
    hits, ours, note = split_dirt(path, overlap(changed, dirty))
    if hits:
        return outcome(target, "dirty-overlap",
                       f"{behind} behind {ref}, not merged: the merge changes {len(hits)} path(s) "
                       f"with uncommitted edits here: {', '.join(sorted(hits)[:8])}{note}")
    marker = take_marker(path)
    if marker is None:
        return outcome(target, "busy", "kipi-update.sh's run marker was taken at the same moment")
    try:
        # HEAD here, not ref: a true merge refuses any staged change. So a tool call in this
        # instant can still refuse it, and the next tick tries again.
        note = level(target, path, ours, "HEAD")
        r = git(path, *attrs, "merge", "--no-edit", "-q", ref, timeout=300)
    finally:
        release_marker(marker)
    if r.returncode != 0:
        why = " ".join((r.stderr or r.stdout).strip().splitlines()[:3])
        if (gitdir / "MERGE_HEAD").exists():
            # Never `merge --abort` here: on a dirty tree it can throw away his edits.
            return outcome(target, "merge-stopped",
                           f"git merge of {behind} commits stopped mid-way after a clean preflight; "
                           f"MERGE_HEAD left in place for Sana, whose Linear ticket this page files: {why}")
        return outcome(target, "refused", f"git merge of {behind} commits refused, tree untouched: {why}")
    after = count(path, f"HEAD..{ref}")
    return outcome(target, "ok" if after == 0 else "measure-failed",
                   f"merged {behind} commits from {ref}, now {after} behind"
                   + (f"; kept the skeleton's version here of {', '.join(kept)}" if keep else "") + note)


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
