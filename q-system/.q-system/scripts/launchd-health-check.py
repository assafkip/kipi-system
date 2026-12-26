#!/usr/bin/env python3
"""Watchdog for the founder's launchd jobs -- surfaces silent job deaths.

Auto-discovers every ~/Library/LaunchAgents/<prefix>*.plist for the OS's base
job families (WATCHED_PREFIXES) plus any instance-local families listed in
EXTRA_PREFIXES_FILE, and Slack-pings (deduped) on TWO silent-death modes:
  1. loaded but its last run exited non-zero (LastExitStatus via `launchctl list`)
  2. installed on disk but NOT loaded into launchd -- so it silently never runs.
     Scar 2026-07-05: com.cole.daily-video was present + scheduled 07:00 but
     unloaded, so it produced no video AND no failure ping (an unloaded job
     cannot ping). Mode 1 alone -- the old com.kipi.*-only check -- was blind to
     both the non-kipi families and the entirely-unloaded case.

Scar: the fractional-cxo income scanners (opp-scan, bolt-on-discovery) exited 127
every day for 6 days (2026-06-24..2026-06-30) after a `kipi update` rsync --delete
wiped their scripts out from under the plists. Nothing surfaced it -- the jobs just
silently stopped hunting income. A prompt cannot watch launchd; this job can. It is
the deterministic backstop that turns a silent 127 into a phone ping within hours.

Every finding also becomes a Linear issue (ASK-181), deduped forever by the SAME
kipi-key fleet-health-daily.py uses for its own launchd checks. A Slack line is
read once and scrolls away; the issue holds state. Slack stays the pointer.

Single notification channel: slack-notify.sh (founder-notifications rule). Silent
no-op if no webhook is configured, so this watchdog never breaks anything.

The watchdog always exits 0 -- it must never become the failing job it reports.

Usage:
  launchd-health-check.py             # check; ping + file Linear issues
  launchd-health-check.py --dry-run   # print findings only; no ping, no issue,
  launchd-health-check.py --dry       #   no state write (--dry / -n are aliases)
  launchd-health-check.py --run-limits [--dry]  # only end runs past their limit

Dry mode makes ONE read-only Linear query (the dedup fetch) so its preview of a
permanent, undeletable action is the real number. It writes nothing: no issue, no
state file, no ping. Any flag that is not a dry alias is REFUSED, never run live.
"""
import json
import os
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

SELF_LABEL = "com.kipi.launchd-health"
FAIL_PING_TTL_SECONDS = 6 * 3600  # re-ping a still-failing job at most this often
HERE = Path(__file__).resolve().parent
NOTIFY_SCRIPT = HERE / "slack-notify.sh"
DRY_FLAGS = ("--dry", "--dry-run", "-n")
STATE_FILE = Path.home() / ".config" / "kipi" / "launchd-health-state.json"
LAUNCH_AGENTS = Path.home() / "Library" / "LaunchAgents"

# Base launchd job families this OS's own automation uses. A prefix that matches
# nothing on a given machine is a harmless no-op. Instance- or client-specific
# families (client slack syncs, brand jobs) live in EXTRA_PREFIXES_FILE below, NOT
# here -- the skeleton propagates fleet-wide via kipi update and must carry no
# single instance's brand names.
WATCHED_PREFIXES = (
    "com.kipi.",
    "com.cole.",         # daily podcast/video GTM pipeline
    "com.claudedaddy.",  # social posters (Pinterest/X/YouTube/refill/repo)
    "com.ask.",          # ASK AI podcast
    "com.assaf.",        # competitive-analysis morning
    "com.accountant.",   # daily_books; founder's books job (ASK-7895)
    "com.leads.",        # daily + respond; founder's lead pipeline (ASK-7895)
    "com.learned.",      # collect/file/respond; learning pipeline (ASK-7895)
)

# Instance-local additions, one prefix per line ('#' starts a comment). Lives in
# the founder's live env (~/.config/kipi/), outside the repo, so client/brand job
# families are watched without being baked into the propagated skeleton. Missing
# file = base set only (harmless no-op).
EXTRA_PREFIXES_FILE = Path.home() / ".config" / "kipi" / "launchd-watch-prefixes.txt"

# Third-party families: never checked, never reported. EVERY other installed
# family is checked, and one that is neither watched nor denylisted is itself a
# finding (`unwatched_family`).
#
# Scar (ASK-1123/ASK-1124, 2026-08-29): the watchdog used to enumerate ONLY the
# watched prefixes. A full sweep found two of seven owned families unwatched --
# io.askconsulting. (11 jobs, one failing undetected for days, ASK-1122) and
# a second owned family (3 jobs, healthy, which is why nobody noticed). An allowlist fails
# silently for every family nobody remembered; a denylist fails as noise. The set
# of third-party vendors on a host is bounded and reviewable; the set of families
# we might one day own is not.
IGNORED_PREFIXES = (
    "com.apple.",
    "com.docker.",
    "com.google.",
    "com.contourdesign.",
    "homebrew.mxcl.",   # Homebrew services (postgresql@15); third-party (ASK-7895)
)

# Host-local denylist additions, same format as EXTRA_PREFIXES_FILE. The skeleton
# ships fleet-wide, so a vendor that only exists on one machine goes here.
IGNORED_PREFIXES_FILE = Path.home() / ".config" / "kipi" / "launchd-ignore-prefixes.txt"

# Labels that are not_loaded ON PURPOSE. A deliberately paused job is not a
# failure, and pinging about one is the alert-fatigue mechanism that teaches the
# founder to ignore this channel entirely.
#
# Scar 2026-07-26: 26 com.cole.* jobs were paused by commenting `com.cole.` out
# of EXTRA_PREFIXES_FILE. That could never work -- load_watched_prefixes() only
# ADDS from that file, so a commented line cannot remove a prefix hardcoded in
# WATCHED_PREFIXES. The pause was real, the silence was not, and one manual run
# fired 26 false pings. Suppression needs its own ledger, not a comment.
#
# Paused labels are still PRINTED (visible, not forgotten) and never pinged.
PAUSED_LABEL_FILES = (
    Path.home() / ".config" / "kipi" / "launchd-paused.txt",
    Path.home() / ".config" / "kipi" / "cole-pause.state",  # the live pause ledger
)


def load_paused_labels():
    """Exact labels (not prefixes) that are intentionally stopped."""
    paused = set()
    for path in PAUSED_LABEL_FILES:
        try:
            lines = path.read_text().splitlines()
        except (FileNotFoundError, NotADirectoryError):
            continue
        for line in lines:
            entry = line.split("#", 1)[0].strip()
            if entry:
                paused.add(entry)
    return paused


def _prefixes_with_file(base, path):
    """`base` plus one prefix per line of `path` ('#' comments). Missing = base."""
    prefixes = list(base)
    try:
        lines = path.read_text().splitlines()
    except FileNotFoundError:
        return tuple(prefixes)
    for line in lines:
        entry = line.split("#", 1)[0].strip()
        if entry and entry not in prefixes:
            prefixes.append(entry)
    return tuple(prefixes)


def load_watched_prefixes():
    """Base families plus any instance-local additions from EXTRA_PREFIXES_FILE."""
    return _prefixes_with_file(WATCHED_PREFIXES, EXTRA_PREFIXES_FILE)


def load_ignored_prefixes():
    """Third-party families plus any host-local additions."""
    return _prefixes_with_file(IGNORED_PREFIXES, IGNORED_PREFIXES_FILE)


def family_of(label):
    """'io.askconsulting.ask-crm' -> 'io.askconsulting.'. A label with fewer than
    three components is its own family, so it is still named, never dropped."""
    parts = label.split(".")
    if len(parts) < 3:
        return label
    return ".".join(parts[:2]) + "."


def normalize_exit(raw):
    """launchctl reports LastExitStatus as a raw wait(2) status. Decode to the
    human exit code: exit 3 arrives as 3<<8 = 768; a signal kill as 128+signal.
    A small value (<256) is already a clean code, so pass it through."""
    if raw == 0 or 0 < raw < 256:
        return raw
    exit_code = (raw >> 8) & 0xFF
    if exit_code:
        return exit_code
    signal_num = raw & 0x7F
    return 128 + signal_num if signal_num else raw


def classify_status(returncode, stdout):
    """Pure classifier for a `launchctl list <label>` result (returncode, stdout):
      ('failing', code)     loaded, last run exited non-zero
      ('not_loaded', None)  plist on disk but not bootstrapped -> never runs
      ('ok', 0)             loaded, last run clean (or a benign KeepAlive restart)
    Split out from job_status so the SIGTERM/live-PID logic below is unit-testable
    without shelling launchctl.

    Benign-restart carve-out (scar 2026-07-18): a KeepAlive job restarts on exit,
    and launchd records the PREVIOUS run's SIGTERM as LastExitStatus while a fresh
    process (a live PID) is already running. `com.cole.linkedin-session` logged
    LastExitStatus=15 with a live PID every cycle and the watchdog paged "exit 15"
    falsely. A SIGTERM (graceful stop, raw wait-status 15) WITH a live PID is that
    relaunch, not a death -> ok. Kept narrow to SIGTERM: a crash-loop
    (SIGKILL/SIGSEGV while KeepAlive relaunches) still pages, and a real exit(15)
    (raw wait-status 15<<8 = 3840, not 15) still pages."""
    if returncode != 0:
        return ("not_loaded", None)
    match = re.search(r'"LastExitStatus"\s*=\s*(-?\d+)', stdout)
    raw = int(match.group(1)) if match else 0
    code = normalize_exit(raw)
    if code == 0:
        return ("ok", 0)
    has_live_pid = re.search(r'"PID"\s*=\s*\d+', stdout) is not None
    terminated_by_sigterm = raw == 15  # raw wait-status 15 = killed by SIGTERM
    if has_live_pid and terminated_by_sigterm:
        return ("ok", 0)
    return ("failing", code)


def job_status(label):
    """Classify a launchd label by shelling `launchctl list <label>`:
      ('unknown', None)     launchctl unavailable -- do not alert
      otherwise -> classify_status(returncode, stdout)
    `launchctl list <label>` exits non-zero when the label is not loaded, which
    is how a silently-unloaded job (present plist, absent from launchd) is caught."""
    try:
        result = subprocess.run(
            ["launchctl", "list", label],
            capture_output=True, text=True, timeout=10,
        )
    except Exception:
        return ("unknown", None)
    return classify_status(result.returncode, result.stdout)


def load_stopped_labels():
    """Every label deliberately stopped, by EITHER source: the pause ledgers above,
    or launchd-intent.json declaring it disabled (ASK-4055, PR #676 round 1).

    The union, not the manifest's resolution. launchd-intent-verify resolves a
    disagreement in the manifest's favour, which is right for a writer deciding
    what to re-arm, and wrong for a reporter: a job paused in a ledger and marked
    enabled in the manifest would be paged as dark, with a body saying it is not
    in the ledger. Either source stopping a job is a deliberate stop; the
    disagreement itself is launchd-intent-verify's conflict report to raise. An
    unreadable manifest leaves the ledgers, so this never reads wider than today.
    """
    stopped = load_paused_labels()
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "iv_for_stopped", Path(__file__).resolve().parent / "launchd-intent-verify.py")
        iv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(iv)
        texts = [t for t in (iv.read_text(q) for q in iv.LEGACY_PAUSED_FILES) if t]
        intent, _conflicts = iv.load_intent(iv.read_text(iv.INTENT_MANIFEST), texts)
        stopped |= {k for k, v in intent.items() if v == iv.DISABLED}
    except Exception:  # noqa: BLE001 - an unreadable manifest leaves the ledgers
        pass
    return stopped


# The producer registry names the jobs that consume tickets. A paused job still
# named there is not an ordinary deliberate pause: new tickets are being routed
# to a consumer that cannot run. It gets one red row per label.
DEFAULT_PRODUCERS_FILE = HERE.parent / "ticket-producers.json"
PRODUCERS_FILE = DEFAULT_PRODUCERS_FILE
TICKET_PRODUCERS_FILE = DEFAULT_PRODUCERS_FILE
HEARTBEAT_JOBS_FILE = HERE.parent / "heartbeat-jobs.json"
LAUNCHD_PLIST_DIR = HERE
PAUSED_CONSUMER_DETAIL = "RED: paused but still named as a ticket consumer"
_CONSUMER_SCRIPT = re.compile(r"[\w.\-/~]+\.(?:py|sh)\b")
_PLIST_SCRIPT = re.compile(r"q-system/\.q-system/scripts/[\w.-]+\.(?:py|sh)\b")


def _producers_file(path=None):
    """The registry to read. Either public name can be pointed at a fixture."""
    if path is not None:
        return Path(path)
    if PRODUCERS_FILE != DEFAULT_PRODUCERS_FILE:
        return Path(PRODUCERS_FILE)
    return Path(TICKET_PRODUCERS_FILE)


def _consumer_script_stem(consumer):
    match = re.search(r"[\w.\-/~]+\.(?:py|sh)\b", consumer or "")
    if not match:
        return ""
    return re.sub(r"\.(?:py|sh)$", "", os.path.basename(match.group(0)))


def _producer_consumers(path=None):
    try:
        data = json.loads(_producers_file(path).read_text())
    except (OSError, ValueError):
        return []
    consumers = []
    for row in data.get("producers") or []:
        consumers.append(row.get("consumer"))
        consumers.extend(rt.get("consumer") for rt in row.get("routes") or []
                         if isinstance(rt, dict))
    return [c for c in consumers if c]


def _consumer_script_path(consumer):
    match = _CONSUMER_SCRIPT.search(consumer or "")
    if not match:
        return ""
    path = match.group(0).replace("\\", "/")
    marker = "q-system/.q-system/scripts/"
    if marker in path:
        return path[path.index(marker):]
    return path


def _launchd_labels_by_script():
    """{script path: launchd labels} from heartbeat-jobs.json and the plists."""
    labels = {}
    try:
        data = json.loads(Path(HEARTBEAT_JOBS_FILE).read_text())
        jobs = data.get("jobs") or {}
        rows = jobs.values() if isinstance(jobs, dict) else jobs
        for row in rows:
            if not isinstance(row, dict):
                continue
            producer, label = row.get("producer"), row.get("launchd")
            if producer and label:
                labels.setdefault(producer, set()).add(label)
    except (OSError, ValueError):
        pass
    try:
        names = os.listdir(LAUNCHD_PLIST_DIR)
    except OSError:
        names = []
    for name in names:
        if not name.endswith(".plist"):
            continue
        label = name[:-len(".plist")]
        try:
            text = (Path(LAUNCHD_PLIST_DIR) / name).read_text()
        except OSError:
            continue
        for match in _PLIST_SCRIPT.finditer(text):
            producer = match.group(0)
            if os.path.basename(producer) in ("install-plist.sh", "kipi-job-pinned.sh",
                                              "heartbeat.py"):
                continue
            labels.setdefault(producer, set()).add(label)
    return labels


def producer_consumer_stems(path=None):
    """Launchd label stems for every script named as a producer/route consumer."""
    stems = set()
    for consumer in _producer_consumers(path):
        stem = _consumer_script_stem(consumer)
        if stem:
            stems.add(stem)
    return stems


def producer_consumer_launchd_labels(path=None):
    """The declared launchd labels for every script consumer in the registry."""
    table = _launchd_labels_by_script()
    labels = set()
    for consumer in _producer_consumers(path):
        labels |= table.get(_consumer_script_path(consumer), set())
    return labels


def paused_route_consumer_labels(paused, path=None):
    """The paused labels that ticket-producers.json still names as consumers."""
    stems = producer_consumer_stems(path)
    declared = producer_consumer_launchd_labels(path)
    if not stems and not declared:
        return set()
    return {label for label in paused
            if label in declared or label.rsplit(".", 1)[-1] in stems}


# A job whose exit code IS its answer (ASK-1687, ASK-2551). io.askconsulting.ask-sameness
# exits 1 when its content gate says FAIL; that is the report working, not the
# job breaking. Counted as a failure, it reopened ASK-1687 on 2026-12-15, hours
# after triage had closed it as a verdict. A declared map, not a word list: the
# job's owner names the exact (label, exit) pairs, and anything not declared
# still pages. Read by this script and by fleet-health-daily.py's detector.
VERDICT_EXITS_FILE = Path(__file__).resolve().parent.parent / "launchd-verdict-exits.json"


def load_verdict_exits(path=None):
    """{label: {exit_code(int): reason}} from launchd-verdict-exits.json; {} if unreadable."""
    try:
        data = json.loads(Path(path or VERDICT_EXITS_FILE).read_text())
    except (OSError, ValueError):
        return {}
    out = {}
    for label, codes in (data.get("jobs") or {}).items():
        out[label] = {int(k): v for k, v in (codes or {}).items() if str(k).lstrip("-").isdigit()}
    return out


def verdict_reason(label, code, verdicts=None):
    """The declared reason when `code` is `label`'s verdict exit, else None."""
    table = load_verdict_exits() if verdicts is None else verdicts
    try:
        return (table.get(label) or {}).get(abs(int(code)))
    except (TypeError, ValueError):
        return None


def failing_problem(label, code):
    """The row for a job whose last run exited `code`, or None when that exit is no failure.
    One place, because discover_problems reads an exit too, for a job with no plist, and an
    exemption added to one of the two was missed by the other (PR 1601 round 4)."""
    if verdict_reason(label, code):
        return None  # its declared verdict exit: the job ran and answered
    if ended_by_limit(label):
        return None  # the run limit ended it; ENDED_LOG holds the line (ASK-6847)
    return (label, "failing", f"exit {code}")


def status_problem(label, paused, paused_consumers=None):
    """The (label, kind, detail) for one job, or None when it is healthy.

    A paused label that ticket-producers.json still names as a consumer is RED,
    not an ordinary deliberate pause. `paused_consumers` is the precomputed set
    for the caller's registry; a direct caller gets it computed once here.
    The job's actual loaded state wins over a possibly stale pause ledger.
    """
    kind, code = job_status(label)
    if kind == "failing":
        return failing_problem(label, code)
    if kind == "ok":
        return None
    if label in paused:
        if paused_consumers is None:
            paused_consumers = paused_route_consumer_labels(paused)
        if label in paused_consumers:
            return (label, "paused_consumer", PAUSED_CONSUMER_DETAIL)
        if kind == "unknown":
            return None
        # Intentional. Reported so it stays visible, never pinged.
        return (label, "paused", "paused on purpose")
    if kind == "unknown":
        return None
    return (label, "not_loaded", "installed but not running")


def job_recovered(label, stopped=None, ran_clean=None):
    """Positive evidence that a bundle member absent from findings recovered.

    Unknown is NOT recovered. A deliberately stopped job and a job whose plist
    is gone are intentionally absent; a clean launchctl status and a declared
    verdict exit are recovered. Used only by legacy bundle retirement.

    `ran_clean` is the caller's launchctl-print probe. Status 0 alone is not
    recovery: a loaded job that has never exited also reports status 0.
    """
    stopped = load_stopped_labels() if stopped is None else stopped
    kind, code = job_status(label)
    if kind == "ok":
        try:
            probe = ran_clean if ran_clean is not None else _fleet_health()._ran_clean
            return bool(probe(label))
        except Exception:  # noqa: BLE001 - no evidence is not recovery
            return False
    if kind == "failing":
        return bool(verdict_reason(label, code))
    if label in stopped:
        return True
    if kind == "not_loaded" and not (LAUNCH_AGENTS / f"{label}.plist").exists():
        return True
    return False


def discover_problems():
    """List (label, kind, detail) for every installed job that is failing or
    installed-but-unloaded, plus one `unwatched_family` finding per family that
    is neither watched nor denylisted. Every plist is checked except self and the
    denylisted families; a watched prefix beats the denylist."""
    problems = []
    unwatched = {}
    paused = load_stopped_labels()
    # The issue's red line is specifically the pause LEDGER naming a consumer.
    # The intent manifest can also stop a job; it is not a producer-routing
    # decision, so it does not turn that job into a dead ticket consumer here.
    paused_ledger = load_paused_labels()
    paused_consumers = paused_route_consumer_labels(paused_ledger) if paused_ledger else set()
    watched = load_watched_prefixes()
    ignored = load_ignored_prefixes()
    checked = set()
    for plist in sorted(LAUNCH_AGENTS.glob("*.plist")):
        label = plist.stem
        is_watched = label.startswith(watched)
        if label == SELF_LABEL or (label.startswith(ignored) and not is_watched):
            continue
        if not is_watched:
            unwatched.setdefault(family_of(label), []).append(label)
        checked.add(label)
        problem = status_problem(label, paused, paused_consumers)
        if problem:
            problems.append(problem)
    # A paused consumer may have no plist on this host any more. It is still a
    # dead route, so it gets the same single red row, once per label. A loaded
    # healthy job is a stale ledger line, not a dead consumer.
    for label in sorted(paused_consumers - checked):
        kind, code = job_status(label)
        if kind == "failing":
            problem = failing_problem(label, code)
            if problem:
                problems.append(problem)
        elif kind == "ok":
            continue
        else:
            problems.append((label, "paused_consumer", PAUSED_CONSUMER_DETAIL))
    for family, members in sorted(unwatched.items()):
        problems.append((family, "unwatched_family",
                         f"{len(members)} installed job(s) in a family neither "
                         f"watched nor denylisted"))
    problems.extend(stale_copy_problems())
    return problems


def stale_copy_problems(module=None):
    """A job that is loaded and exits 0 can still be running an old COPY of its
    script (ASK-7790: two janitor merges on 2026-12-21 were not live until an
    agent ran the installer by hand). deployed_copies.stale() compares each copy
    to origin/main. A check that could not run is a finding too: unknown is not
    current."""
    try:
        if module is None:
            import importlib.util
            spec = importlib.util.spec_from_file_location(
                "deployed_copies", HERE / "deployed_copies.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        return list(module.stale(module.ROOT, Path.home(), LAUNCH_AGENTS))
    except Exception as exc:  # noqa: BLE001
        return [("deployed-copies", "stale_copy",
                 f"check could not run: {exc.__class__.__name__}: {exc}"[:300])]


def load_state():
    try:
        return json.loads(STATE_FILE.read_text())
    except Exception:
        return {}


def write_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2))


_NOTIFY_CHANNEL = None


def notify_channel_configured():
    """True when a page could actually leave this machine.

    Borrowed, not re-derived: `fable-escalate.py` already owns the Python read of
    whether slack-notify.sh has a destination to write to, and a second copy here
    is the drift `fleet-homogeneity` exists to stop. Loaded through the same
    lazy-importlib shape as `_fleet_health` / `_intent_module`, so its absence
    cannot stop the watchdog.

    That destination is LINEAR, not Slack, since 2026-08-10. This paragraph used
    to name the retired webhook resolution order (an env var, then
    a state file) and it outlived the channel by four days --
    which is the same way sp-7773af84 stayed invisible. The resolution order is
    deliberately NOT restated here; it belongs to the function being borrowed.

    A load failure answers False -- "delivery unknown". The caller reads that as
    NOT delivered, which costs a repeated ping and never costs a missed one. That
    is the same trade `check()` in launchd-intent-verify.py already made: a
    duplicate is the failure this system is allowed to have.
    """
    global _NOTIFY_CHANNEL
    if _NOTIFY_CHANNEL is None:
        import importlib.util

        try:
            spec = importlib.util.spec_from_file_location(
                "fe", HERE / "fable-escalate.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            _NOTIFY_CHANNEL = module.notify_channel_configured
        except Exception:  # noqa: BLE001
            _NOTIFY_CHANNEL = lambda: False  # noqa: E731
    return _NOTIFY_CHANNEL()


_NOTIFY_SENDER = False


def _notify_sender():
    """fable-escalate.py's `notify_send`, or None when it cannot be loaded.

    Same lazy-importlib borrow as `notify_channel_configured` above, and for the
    same reason: that module is the single Python reader of slack-notify.sh's
    delivery verdict, and a second copy here is the drift `fleet-homogeneity`
    exists to stop. None means "delivery unknowable", which the caller reads as
    NOT delivered.
    """
    global _NOTIFY_SENDER
    if _NOTIFY_SENDER is False:
        import importlib.util

        try:
            spec = importlib.util.spec_from_file_location(
                "fe_send", HERE / "fable-escalate.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            _NOTIFY_SENDER = module.notify_send
        except Exception:  # noqa: BLE001
            _NOTIFY_SENDER = None
    return _NOTIFY_SENDER


def notify_label():
    """The label slack-notify.sh prefixes to every alert it files.

    Retirement looks up the legacy aggregate under the fingerprint of the
    message the notifier actually filed, so this is the same resolution the
    shell script runs: explicit env first, then the git checkout basename, then
    the degenerate-label guard. A mismatch here leaves the old aggregate open
    next to its per-job replacements.
    """
    label = os.environ.get("KIPI_NOTIFY_LABEL") or os.environ.get("KIPI_INSTANCE_NAME") or ""
    if not label:
        top = ""
        try:
            result = subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                capture_output=True, text=True, timeout=10)
            if result.returncode == 0:
                top = result.stdout.strip()
        except Exception:  # noqa: BLE001 - fall back to the working directory
            pass
        if not top:
            top = os.getcwd()
        label = os.path.basename(top)
    if label in ("", "/", ".", ".."):
        label = "unknown-project"
    return label


def notify_message(message):
    """`message` as slack-notify.sh files it, with the instance prefix."""
    return f"[{notify_label()}] {message}"


def send_ping(message):
    """Attempt the page. Returns True only when it could actually have LEFT.

    Scar (PR #134 review, major): this returned None on every path, and
    `run_intent_check` recorded the run as seen regardless. slack-notify.sh is a
    silent no-op that STILL EXITS 0 when no webhook resolves -- its own header
    says so -- so neither its exit code nor "the subprocess started" distinguishes
    a delivered page from a swallowed one. Measured on the shipped code with no
    webhook and a dead filer: 0 findings reached Linear, the message was never
    sent, the run was committed anyway, and the following 12 runs were silent.

    Scar (PR #134 review round 5, same class one layer down, reproduced before
    fixing): the fix above still ended in `return proc.returncode == 0`, and
    slack-notify.sh exits 0 after a curl that never reached Slack -- its last line
    is `curl ... || true`. Measured with the webhook pointing at a refused port:
    curl failed, this returned True, run_intent_check committed the run, and the
    next 13 scheduled runs were silent. A configured channel says a page COULD
    leave the machine; it never said this one did.

    The POST outcome exists in exactly one place -- inside slack-notify.sh -- so
    it is now REPORTED from there, through that script's EXIT CONTRACT (ASK-534
    gave it distinct codes after auditing every caller), and read by one shared
    function, `fable-escalate.notify_send`, rather than re-inferred here. Borrowed
    through the same lazy importlib shape as `notify_channel_configured`, and a
    load failure answers False: delivery unknown reads as not delivered, which
    costs a duplicate ping and never a missed one.

    Scar (codex review of PR #134, round 7): for one merge this paragraph credited
    an env-var side channel that this branch built and then DELETED when
    origin/main's exit contract replaced it. The code was right; the comment named
    a mechanism that existed nowhere in this file, which is the reading the next
    branch would have trusted. The deleted design is recorded once, in
    `fable-escalate.notify_send`'s docstring where that decision was made, and
    NOT restated here -- so this file naming it again is by definition stale, and
    test 15 in test_launchd_health_check.py fails on the bare name.

    HONEST BOUNDARY: True means Slack accepted the POST, not that a human saw it.
    slack-notify.sh's fixture guard refuses to page on a loopback
    KIPI_LINEAR_API_URL -- that now reports `refused-fixture`, so it reads as NOT
    delivered here instead of as a page. Tests stub send_ping regardless (finding
    2 of the round-2 review); production has no loopback Linear URL.
    """
    if not NOTIFY_SCRIPT.exists():
        return False
    if not notify_channel_configured():
        return False
    send = _notify_sender()
    if send is None:
        return False
    try:
        return bool(send(message, notify=str(NOTIFY_SCRIPT))["delivered"])
    except Exception:  # noqa: BLE001
        return False


def is_dry_run(args):
    """True when a dry alias was typed. Answers only that; see parse_mode."""
    return any(arg in DRY_FLAGS for arg in args)


def parse_mode(args):
    """('live'|'dry'|'refuse', unrecognized_flags).

    Scar (ASK-181): dry mode used to be `"--dry" in sys.argv`, an exact string
    match. `--dry-run` -- the flag this job's own migration checklist tells the
    verifier to type -- did not match, so a read-only check silently took the LIVE
    path and pinged the founder's phone.

    Widening the accept-list fixed that one typo and left the shape intact: every
    OTHER near-miss (`--dry-run=1`, `--dryrun`, `--dry_run`, `-dry`) still armed
    the live path. So an unrecognized flag now REFUSES the run instead of guessing.
    An unknown flag alongside a valid dry one also refuses -- if part of the
    command line is unparsed, the operator's intent is unknown, and the safe
    reading of an unknown intent is 'do nothing'.

    launchd invokes this script with no arguments, so refusing cannot stop the
    scheduled run; it only stops a hand-typed command from doing more than the
    operator asked."""
    unrecognized = [arg for arg in args if arg not in DRY_FLAGS]
    if unrecognized:
        return ("refuse", unrecognized)
    return ("dry" if is_dry_run(args) else "live", [])


# --- findings reach Linear, not only Slack -----------------------------------
# Bar 2 of the job-migration contract (ASK-181). The detector ids below are
# fleet-health-daily.py's, not new ones: that job runs the same two checks at
# 08:15 and files against those keys. Sharing the key means a job both of them see
# is ONE permanent issue; a private namespace here would file a second one every
# time, and Linear issues are not deleted in this fleet.
LINEAR_DETECTOR_BY_KIND = {
    "failing": "launchd-failing",
    "not_loaded": "launchd-dark",
    # "paused" is deliberate, recorded in the pause ledger, and never filed.
}

_FLEET_HEALTH = None


def _fleet_health():
    """Lazily load fleet-health-daily.py -- the one place that defines a finding's
    Linear key and how it gets filed. Loaded on demand so a healthy run (the
    common case) pays nothing, and so an import error cannot stop the watchdog."""
    global _FLEET_HEALTH
    if _FLEET_HEALTH is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("fh", HERE / "fleet-health-daily.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _FLEET_HEALTH = module
    return _FLEET_HEALTH


_ALERT_TO_LINEAR = None


def _alert_to_linear():
    """Lazily load alert-to-linear.py for whole-batch legacy migration."""
    global _ALERT_TO_LINEAR
    if _ALERT_TO_LINEAR is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "a2l_watchdog", HERE / "alert-to-linear.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _ALERT_TO_LINEAR = module
    return _ALERT_TO_LINEAR


def retire_legacy_alerts(alerts):
    """Retire the old aggregate only after every per-job alert landed.

    `alerts` is (message, delivered) for this run's due alerts. A failed or
    undelivered job keeps the aggregate open, because it is still the only
    ticket carrying that job. Migration failures never stop the watchdog.
    """
    try:
        return _alert_to_linear().retire_legacy_watchdog_batch(alerts)
    except Exception as exc:  # noqa: BLE001 - migration must not stop the watchdog
        print(f"legacy aggregate retirement skipped: "
              f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return []


def linear_findings(problems):
    """Turn watchdog problems into fleet-health finding dicts, ready to file."""
    fleet_health = _fleet_health()
    findings = []
    for label, kind, detail in problems:
        detector = LINEAR_DETECTOR_BY_KIND.get(kind)
        if detector is None:
            continue
        # fleet-health-daily.py RENDERS these, it does not just name their key.
        # Both scripts file against one kipi-key and `finding_hash` covers title
        # and body, so a second rendering here made every alternating run see a
        # stale hash: a Linear rewrite and a "1 updated" Slack line twice a day on
        # an unchanged fleet (PR #19 round-3 review, major). Rendering is safe to
        # delegate for the same reason the key is: this path only runs when
        # fleet-health-daily.py loaded, and `file_linear_findings` already reports
        # its ABSENCE as owed-but-unfiled rather than letting it raise.
        finding = fleet_health.launchd_finding(detector, label, detail)
        finding["key"] = fleet_health.finding_key(detector, label)
        finding["detector"] = detector
        findings.append(finding)
    return findings


def file_linear_findings(problems, apply=True):
    """File the findings as deduped Linear issues. Never raises.

    A watchdog that dies because Linear is unreachable stops watching launchd --
    which is precisely the silent death it exists to catch. A filing failure is
    counted and printed, never propagated.

    With apply=False nothing is created; the same filer still runs its dedup so a
    dry preview reports the real number instead of a second, looser estimate.

    Every return path sets `skipped_no_key` to the number of problems that were
    OWED an issue and did not get one. Counting the findings we managed to build
    would report 0 for the one failure that matters most -- fleet-health-daily.py
    missing entirely, which is the `kipi update` rsync --delete scar this watchdog
    exists for."""
    owed = sum(1 for _, kind, _ in problems if kind in LINEAR_DETECTOR_BY_KIND)
    try:
        findings = linear_findings(problems)
    except Exception as exc:  # noqa: BLE001
        print(f"linear findings could not be built: {exc}", file=sys.stderr)
        return {"created": 0, "existing": 0, "skipped_no_key": owed, "owed": owed}
    if not findings:
        return {"created": 0, "existing": 0, "skipped_no_key": 0, "owed": 0}
    filer = _fleet_health()
    migration = {}
    try:
        import inspect
        if "recovery_check" in inspect.signature(
                filer.file_findings).parameters:
            try:
                stopped = load_stopped_labels()
            except Exception:  # noqa: BLE001 - unknown stopped is not recovery
                stopped = set()
            migration["recovery_check"] = (
                lambda label: job_recovered(label, stopped))
    except (TypeError, ValueError):
        pass  # an older filer has no recovery-evidence contract
    try:
        outcome = filer.file_findings(
            findings, apply=apply, filer="launchd-health-check.py",
            bundle=False, **migration)
    except Exception as exc:  # noqa: BLE001
        print(f"linear filing skipped: {exc}", file=sys.stderr)
        return {"created": 0, "existing": 0, "skipped_no_key": len(findings),
                "owed": len(findings)}
    # The DENOMINATOR travels with the outcome. `file_findings` reports which
    # findings landed; only this side knows how many were owed an issue, and
    # without that number the reporter below can only trust the failure buckets
    # it happens to know the names of.
    outcome["owed"] = len(findings)
    by_key = outcome.get("by_key")
    if by_key:
        outcome["per_job"] = {
            f["subject"]: by_key.get(f["key"], "unreported")
            for f in findings
        }
    return outcome


# Buckets that mean "the board HAS this finding". Everything owed and not in one
# of these counts as unfiled. An ALLOWLIST on purpose (PR #19 review, major):
# `file_findings` grows buckets -- ASK-204 added `updated`, `reopened`, `relisted`
# and `errors` -- and a reporter that names FAILURE buckets goes silently dark the
# first time a new one lands upstream. That is exactly how a refused Linear write
# came to print byte-for-byte like a clean run here. A new bucket now has to be
# declared landed before it stops being counted as unfiled.
LANDED_BUCKETS = ("created", "existing", "updated", "reopened", "relisted")

# Buckets that mean "this RUN put something in front of a human". A strict subset
# of LANDED_BUCKETS, and the difference is the whole point.
#
# Scar (codex review of PR #135, major, reproduced before fixing): run_intent_check
# read LANDED_BUCKETS for its delivery verdict. Two different questions were being
# answered by one list. "Does the board HAVE this finding" is filing coverage, and
# `existing` belongs in it -- the issue is there, nothing is unfiled. "Did anyone
# get TOLD on this run" is delivery, and `existing` is precisely the case where the
# answer is no: the issue was filed on some earlier run, this run changed nothing,
# and Linear sends no notification for a no-op. So a drift whose issue was already
# open, on a run where the Slack webhook was dead, handed the state writer
# delivered=True. Measured on the shipped code: commit(delivered=True) with
# slack=False and existing=1, and the real ping_decision then returns nothing for
# 12 consecutive runs -- the next page at run 14, six days at 2 runs/day, for an
# alert that never left the machine.
#
# Declared as its own allowlist rather than derived by subtracting `existing`,
# because subtraction fails OPEN: a bucket added to LANDED_BUCKETS upstream would
# silently become delivery and suppress alerts. test_launchd_health_check.py pins
# the difference between the two lists as exactly {"existing"}, so a new bucket
# goes red until somebody decides which of the two questions it answers.
DELIVERING_BUCKETS = ("created", "updated", "reopened", "relisted")


def unfiled_count(outcome):
    """How many findings were OWED an issue and did not get one.

    Falls back to `skipped_no_key` when the outcome carries no `owed` -- an
    outcome built by hand or by an older copy of this pair mid-`kipi update`
    degrades to the pre-fix number rather than to a wrong one.
    """
    fallback = outcome.get("skipped_no_key", 0)
    if "owed" not in outcome:
        return fallback
    landed = sum(outcome.get(bucket, 0) for bucket in LANDED_BUCKETS)
    return max(outcome["owed"] - landed, fallback)


def job_filing_failed(outcome, label):
    """True/False when the filer reported per-job outcomes; None when it did not.

    None means an older or stubbed filer returned only aggregate buckets. The
    caller keeps the old conservative batch warning for that case rather than
    inventing an attribution the data cannot support. A bucket the filer did
    not report for this job is treated as not filed, the same allowlist rule
    `unfiled_count` applies to the whole batch.
    """
    per_job = outcome.get("per_job")
    if per_job is None:
        return None
    return per_job.get(label, "unreported") not in LANDED_BUCKETS


def linear_report_line(outcome, dry_run):
    """The filing result as one line that cannot lie by omission.

    Scar (ASK-181 review): the old line printed `created` and `existing` only.
    `file_findings` catches its own network errors and returns
    {created: 0, existing: 0, skipped_no_key: N}, so 'Linear is unreachable and N
    findings went nowhere' printed byte-identically to 'the fleet is clean, nothing
    to file'. Every instance without a Linear API key takes that branch, and this
    script ships fleet-wide. `unfiled` is what separates empty from broken.

    Second scar (PR #19 review): `unfiled` read ONE bucket by name. When ASK-204
    taught `file_findings` to catch a per-finding write failure and return it as
    `errors` instead of raising, this line went silent on the exact failure the
    first scar was about. It now reads owed-minus-landed (`unfiled_count`), so the
    number cannot be defeated by a bucket added upstream.

    This stays a SEPARATE formatter from fleet-health-daily's `outcome_line`: this
    script has to be able to report that fleet-health-daily.py is missing, which is
    the rsync --delete scar it was built for. It cannot import its own reporter
    from the file whose absence it reports. Both are pinned by tests."""
    verb = "would-file" if dry_run else "filed"
    prefix = "[dry] " if dry_run else ""
    return (f"{prefix}linear: {verb}={outcome['created']} "
            f"already-tracked={outcome['existing']} unfiled={unfiled_count(outcome)}")


_INTENT = None


def _intent_module():
    """Lazily load launchd-intent-verify.py (sp-2c7e5819). Same importlib shape as
    _fleet_health: loaded on demand, and its absence cannot stop the watchdog."""
    global _INTENT
    if _INTENT is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "iv", HERE / "launchd-intent-verify.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _INTENT = module
    return _INTENT


def file_intent_coverage(intent, findings, coverage_tuple, dry_run):
    """File the coverage gap as ONE Linear issue. Pages nobody. Returns nothing.

    A SEPARATE call from the drift filing, and it returns nothing on purpose.
    Scar (codex review of PR #135, major): the undeclared set reached no channel
    at all, and the obvious fix -- append the roll-up to the drift batch -- would
    have walked straight back into rounds 8 and 9. `run_intent_check` computes its
    delivery verdict from the buckets `file_findings` returns, and a coverage
    issue landing `created` in that same outcome would have counted as the DRIFT
    alert's delivery: commit(delivered=True) with the real page still on the
    floor, and 12 silent runs after it. Two questions, two calls, and this one
    hands its caller no number it could accidentally add.

    Deliberately BEFORE the `if not due` return in run_intent_check. Coverage is
    the state of a run with no drift at all -- 47 undeclared jobs and nothing due
    is the shape of every run on this machine today -- so filing it only on a
    drifting run would leave it as unreachable as it was.

    Never raises, for the same reason as the rest of this file: a watchdog that
    dies over a Linear failure stops watching launchd.

    RETIRED FROM LINEAR (ASK-592, sp-3e2d479d, 2026-12-14). The rollup reopened
    ASK-592 on every run while any job was undeclared (163 of ~160), including
    right after a recorded triage close, and the 12-12 and 12-13 triage found no
    one acts on it. Founder 2026-12-13: a run must not create tickets, and a ticket
    needs a consumer and an action. The count still prints here every run; drift on
    a DECLARED job still files and pages through run_intent_check.
    """
    try:
        rolled = intent.coverage_findings(
            findings, coverage_tuple, _fleet_health().finding_key)
    except Exception as exc:  # noqa: BLE001
        print(f"intent coverage could not be counted: {exc}", file=sys.stderr)
        return
    if not rolled:
        return
    declared, total = coverage_tuple
    print(f"intent coverage: {total - declared} of {total} installed job(s) undeclared; "
          "log only, not filed to Linear (ASK-592)")


def run_intent_check(dry_run, broken_labels=frozenset()):
    """Verify declared intent against launchd's override DB; print, ping, file.

    Never raises. A watchdog that dies because the intent manifest is malformed
    stops watching launchd, which is the silent death it exists to catch -- the
    same contract `file_linear_findings` keeps for Linear.

    The result is REPORTED even when it could not run. An intent verifier that
    fails to parse `launchctl print-disabled` and prints nothing is
    indistinguishable from one that found no drift, and the second reading is the
    one a reader defaults to (the `unfiled=` scar on `linear_report_line`, ASK-181).
    """
    try:
        intent = _intent_module()
    except Exception as exc:  # noqa: BLE001
        print(f"intent verification unavailable: {exc}", file=sys.stderr)
        return
    try:
        findings, due, (declared, total), commit = intent.check(dry_run=dry_run)
    except Exception as exc:  # noqa: BLE001
        print(f"intent verification COULD NOT RUN: {exc}", file=sys.stderr)
        return

    for label, kind, detail in findings:
        # ASK-1124: io.askconsulting.ask-crm-morning-refresh was failing and the
        # only line it produced was "no declared intent", which reads as
        # paperwork. A job the watchdog reports as broken gets that line instead.
        if kind == "undeclared" and label in (broken_labels or ()):
            continue
        print(f"INTENT-{kind.upper()}: {label} -- {detail}")
    print(f"intent coverage: {declared}/{total} installed jobs declared")
    file_intent_coverage(intent, findings, (declared, total), dry_run)

    # `commit` records the consecutive-run counts and is deliberately called
    # AFTER delivery on every path that has one. Recording first meant a crash
    # between the write and send_ping suppressed an alert that was never sent
    # (see check()'s docstring). Nothing to deliver commits immediately: the
    # counts still have to advance for a job that stopped drifting.
    if not due:
        commit()
        return
    if dry_run:
        print(f"[dry] would ping intent drift for {len(due)} job(s)")
        commit()  # a no-op in dry mode; called so the paths stay symmetrical
        return

    drift = [(label, kind, detail) for label, kind, detail, _ in due]
    try:
        outcome = _fleet_health().file_findings(
            intent.linear_findings(drift, _fleet_health().finding_key),
            apply=True, filer="launchd-intent-verify.py")
        unfiled = max(len(drift) - sum(outcome.get(b, 0) for b in LANDED_BUCKETS), 0)
        # Counted from the outcome directly, NOT as len(drift) - unfiled. The two
        # numbers answer different questions (see DELIVERING_BUCKETS) and deriving
        # one from the other is what let `existing` cross from coverage into
        # delivery in the first place.
        told = sum(outcome.get(b, 0) for b in DELIVERING_BUCKETS)
    except Exception as exc:  # noqa: BLE001
        print(f"intent findings NOT filed to Linear: {exc}", file=sys.stderr)
        unfiled = len(drift)
        told = 0

    message = intent.ping_message(due)
    if unfiled:
        message += f" [NOT filed to Linear: {unfiled}]"
    delivered = send_ping(message)

    # Deliver-then-record is only half the contract. The other half is that
    # "delivered" has to be TRUE. Scar (PR #134 review, major): commit() ran
    # unconditionally, so a run where Linear filed nothing AND no webhook was
    # configured still advanced the consecutive-run counts. Measured on the
    # shipped code: runs=1 persisted with nothing sent, and runs 2 through 13
    # were silent -- the next page came only at run 14, because ping_decision
    # re-alerts at 1 and at multiples of REPEAT_EVERY_RUNS and at nothing else.
    # A phantom receipt for an undelivered alert is the exact failure this whole
    # verifier exists to catch, one layer up.
    #
    # The refusal itself now lives in check()'s commit(), the single writer of
    # the state file (PR #134 round 4: the same class came back through main(),
    # which had its own copy of the ordering rule and got it wrong). What this
    # caller owns is the part the writer cannot see -- WHICH channel failed --
    # so it reports that and hands the writer a truthful verdict.
    #
    # The verdict is a claim about the WHOLE batch, because commit() is one call
    # that writes the run counts for every label in it. Scar (codex review of
    # PR #135, major, reproduced before fixing): the verdict was `told or
    # delivered`, and `told` counts findings. One job in a batch of two landing
    # `created` therefore recorded the OTHER one as seen. `file_findings` loops
    # per finding (fleet-health-daily.py), so a batch coming back part `created`
    # and part `existing` (already on the board, Linear notifies nobody) or part
    # `errors` (that one write refused) is the ordinary shape of a multi-job run,
    # not an exotic one. Measured on the shipped code with created=1, existing=1
    # and a dead webhook: commit(delivered=True), and the real ping_decision then
    # returns nothing for 12 consecutive runs for the job nobody was told about.
    #
    # Every prior round's fixture was a batch of ONE, where partial cannot occur.
    # That is how this class survived four reviews of this same function, so the
    # suite now pins the two-job batch specifically.
    #
    # Slack is compared against the same denominator on purpose: `ping_message`
    # renders one line covering every due job, so a delivered ping tells the
    # founder about all of them and a dead one about none.
    everyone_told = told >= len(drift)
    if not (everyone_told or delivered):
        # Zero and partial are reported as different words. They are different
        # states -- "the alert went nowhere" and "half of it went somewhere" --
        # and an operator reading the run log has to be able to tell which one
        # they are looking at without counting.
        what = "NOT delivered" if not told else "only PARTLY delivered"
        print(f"intent alert {what} (linear: {told} of {len(drift)} job(s) "
              f"newly filed or changed, slack: not delivered) -- run counts "
              f"NOT recorded, the next run re-alerts {len(drift)} job(s)",
              file=sys.stderr)
    commit(delivered=bool(everyone_told or delivered))


def job_alert_message(label, kind, detail):
    """One job's alert line. The label is the identity, so it leads.

    ASK-7895: the old aggregate rendered every due job into one message, which
    alert-to-linear.py's rollup rule fingerprinted as one condition. A line per
    job is what makes the job label part of the fingerprint input.
    """
    shown = "installed but NOT running" if kind == "not_loaded" else detail
    return f"launchd watchdog: {label} ({shown})"


def problems_to_ping(problems, state, now):
    """Problems whose kind changed since the last ping, or whose last ping is
    older than the TTL (dedupe spam, but re-ping when failing -> not_loaded)."""
    due = []
    for label, kind, detail in problems:
        # A deliberate pause is never a page, whether ordinary or still named
        # as a ticket consumer. discover_problems() keeps both visible in the
        # report (paused_consumer is the RED row). The phone stays quiet because
        # exec_ticket_gate.consumer_verdict() routes new tickets to a live
        # fallback: a documented pause with a resume date is not a 6-hourly
        # failure, and paging it is the false-alarm scar above.
        if kind in ("paused", "paused_consumer"):
            continue
        prev = state.get(label, {})
        kind_changed = prev.get("kind") != kind
        last_pinged = prev.get("pinged_at", 0)
        if kind_changed or now - last_pinged >= FAIL_PING_TTL_SECONDS:
            due.append((label, kind, detail))
    return due


def record_pings(state, due, now, delivered):
    """The ONLY writer of `pinged_at`. Refuses to record a page that never left.

    `delivered` is a required positional argument, not a keyword with a default
    and not an `if` at the call site, because the same class of defect has now
    come back four times in one review (see send_ping's docstring, and
    launchd-intent-verify's `commit`). Each time the fix was correct at the site
    that was named and the next entry point re-derived the rule and got it wrong.
    A caller that wants a run marked as pinged has to produce a verdict to get
    here; a fifth caller added later inherits the refusal instead of having to
    remember it.

    Scar (PR #134 review round 6, reproduced on the shipped code before fixing):
    run() called `send_ping(message)` and threw the verdict away, then wrote
    `pinged_at` for every due job. Measured with KIPI_SLACK_WEBHOOK pointed at a
    refused port: send_ping returned False, nothing reached Slack, and the state
    file still recorded the page -- which `problems_to_ping` reads as "already
    told them", suppressing the re-alert for FAIL_PING_TTL_SECONDS (6h). Not
    recording is the safe direction: it costs a duplicate ping and never a
    missed one.

    Silence about the failure was the other half. The intent path prints when
    nothing took its alert; this one printed nothing at all, so a log reading
    `NOT_LOADED: com.kipi.x` was byte-identical whether the founder's phone rang
    or the webhook was revoked. It now says which.
    """
    if not delivered:
        print(
            f"launchd watchdog: {len(due)} alert(s) were due and no channel took "
            f"them -- ping times NOT recorded, the next run re-alerts.",
            file=sys.stderr,
        )
        return False
    for label, kind, detail in due:
        state[label] = {"pinged_at": now, "kind": kind, "detail": detail}
    return True


def publish_heartbeat_pauses(dry_run, run_cmd=None):
    """Tell the GitHub heartbeat check which of its jobs are paused (ASK-592).

    This job is the ONE writer of heartbeat.PAUSED_VAR: it already reads the pause
    ledger and runs twice a day on the Mac. Before this, pausing linear-dor in
    launchd-paused.txt opened a `missing` issue on GitHub 48h later (#1026), which
    fleet-health copied into Linear (ASK-6591). Never raises: a watchdog that dies
    over a publish stops watching launchd.
    """
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location("hb_pub", HERE / "heartbeat.py")
        hb = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hb)
        table = hb.load_table(hb.JOBS_FILE)
        jobs = hb.paused_jobs(table, load_paused_labels())
        if dry_run:
            print(f"heartbeat pauses (dry run, not published): {', '.join(jobs) or 'none'}")
            return
        res = hb.publish_paused(table, load_paused_labels(),
                                **({"run": run_cmd} if run_cmd else {}))
        print(f"heartbeat pauses: {', '.join(jobs) or 'none'}; {res}")
    except Exception as exc:  # noqa: BLE001
        print(f"heartbeat pauses NOT published: {exc}", file=sys.stderr)


def close_recovered_tickets(dry_run):
    """The other half of filing: a job back at exit 0 (or its declared verdict
    exit) closes its own launchd-failing ticket (ASK-2551). Never fatal to the
    watchdog. Its own function so a test stubs it like file_linear_findings."""
    try:
        closed = _fleet_health().close_recovered_launchd(
            apply=not dry_run, filer="launchd-health-check.py")
        print(f"{'[dry] would close' if dry_run else 'linear: closed'} on recovery "
              f"{closed['closed']} (errors {closed['errors']})")
    except Exception as exc:  # noqa: BLE001
        print(f"recovery close skipped: {type(exc).__name__}", file=sys.stderr)


def run(dry_run):
    problems = discover_problems()

    # BEFORE the early return below, not after. `problems` is empty exactly when
    # every watched job is loaded and healthy -- which is the state a job running
    # against an explicit pause decision produces. Wiring the intent check after
    # the `if not problems: return` would make it dead on the only fleet state it
    # exists to judge. After discovery (ASK-1124), so it knows which jobs are
    # already reported as broken.
    run_intent_check(dry_run, broken_labels=frozenset(
        label for label, kind, _ in problems if kind in ("failing", "not_loaded")))
    publish_heartbeat_pauses(dry_run)
    # BEFORE the early return too: a recovery is exactly the all-healthy state
    # (PR #1201 round 1, minor 3: placed after it, it never ran on recovery).
    close_recovered_tickets(dry_run)

    if not problems:
        if dry_run:
            print("all watched launchd jobs healthy (loaded, exit 0)")
        elif STATE_FILE.exists():
            write_state({})  # everything recovered; clear ping history
        return

    for label, kind, detail in problems:
        print(f"{kind.upper()}: {label} -- {detail}")

    state = load_state()
    now = int(time.time())
    due = problems_to_ping(problems, state, now)

    # ONE filer for both modes. Dry used to count the findings it built while live
    # counted what survived dedup, so the dry preview of a permanent action
    # over-reported (review finding 2). Two readers of one input is the defect.
    filed = file_linear_findings(problems, apply=not dry_run)
    print(linear_report_line(filed, dry_run))

    if dry_run:
        print(f"[dry] would ping {len(due)} job(s)")
        return

    if due:
        unfiled = unfiled_count(filed)
        alert_outcomes = []
        for label, kind, detail in due:
            message = job_alert_message(label, kind, detail)
            failed = job_filing_failed(filed, label)
            if failed is None:
                failed, not_filed = bool(unfiled), unfiled
            else:
                not_filed = 1
            if failed and kind in LINEAR_DETECTOR_BY_KIND:
                # Slack is the only channel the founder actually reads. Fixing
                # the stdout counter alone would leave this alert saying "here
                # is the problem" while the issue meant to hold it never reached
                # the board. Only the job whose own filing failed carries the
                # warning; a batch-wide count on every job mislabels the ones
                # that landed.
                message += f" [NOT filed to Linear: {not_filed}]"
            delivered = send_ping(message)
            # alert-to-linear fingerprints the notifier's prefixed text, so
            # retirement must see that same identity, not the raw message.
            alert_outcomes.append((notify_message(message), delivered))
            record_pings(state, [(label, kind, detail)], now, delivered)
        # Every per-job alert is its own alert-to-linear process. Only this
        # caller saw the whole set, so only it may retire the legacy aggregate.
        retire_legacy_alerts(alert_outcomes)

    problem_labels = {label for label, _, _ in problems}
    for label in [k for k in state if k not in problem_labels]:
        state.pop(label)  # recovered since last run

    write_state(state)


# --- run limits: a run that never ends (ASK-6847) -----------------------------
# WHY. launchd never starts a job while its last run is alive, so a hung run is
# silent: no new run, and LastExitStatus still 0 from the last good one. Every
# check above reads an exit, and a hung run has none.
#
# WHY A LIMIT ALONE IS NOT ENOUGH. 2026-12-23, 06:44 to 10:16 PT: the Mac was
# starved (jobs of 1 to 3 s took up to 271 s), and the founder's brief ran 154
# minutes against a normal 2 and then delivered. Past its limit a run is ended
# only when it also SITS: no processor time and no new process for IDLE_S. A run
# still working is ended at the later of HARD_S and four limits, above the longest
# slow run that finished (mail triage, 204 minutes).
#
# THE ONE LOG LINE goes to ENDED_LOG, never to Linear (founder: no alert opens a
# ticket). Its reader is problem-classes.json C22: queue-throughput-watch.py
# refreshes it, and problem_classes.py stops a third patch on a job that returns.
RUN_DIR = Path.home() / ".local" / "state" / "kipi" / "run-limits"
ENDED_LOG = RUN_DIR / "ended.log"
LAUNCHD_LOG = Path("/var/log/com.apple.xpc.launchd/launchd.log")
# REPORT ONLY until this file says otherwise: one label per line may be ended, `*` for
# all. No file means every line reads "would end" and nothing is ended.
END_FILE = Path.home() / ".config" / "kipi" / "run-limits-end.txt"
# Never ended, whatever END_FILE says: these copy, move, commit or remove in repos, and a
# cut in the middle of a write is worse than a hang. Each gets its line and stays.
# A LIST OF PROOFS OWED, not a final state: a hung dispatch stops every project. A label
# leaves for MAY_END once a cut run on a copy is shown to leave no lock and no half-done
# change, or the next run is shown to repair it. Dispatch first, lessons-daily last.
NEVER_END = {
    "com.kipi.lessons-daily": "copies files into every project",
    "com.kipi.instance-mirror-push": "pushes branches in several repos",
    "com.kipi.checkout-follow": "moves several checkouts",
    "com.kipi.dispatch": "cuts work trees in several repos",
    "com.kipi.fleet-health": "reinstalls jobs",
    "com.kipi.worktree-reaper": "removes work trees",
    "com.kipi.disk-janitor": "removes work trees and files",
    "com.kipi.disk-janitor-floor": "removes work trees and files",
    "com.chief.deploy": "moves three checkouts",
    "io.askconsulting.ask-state-commit": "commits",
    "com.chief.runs": "pushes a record branch",
    "com.kipi.pr-owner": "merges and updates PRs",
    "com.kipi.cap-ladder": "starts ticket runs through another script",
    "com.kipi.sent-mail-audit": "moves its own work tree",
    "com.kipi.voice-scope-audit": "moves its own work tree",
}
# Sorted by hand as safe to end although the reader below matches them: {label: why}.
MAY_END = {
    "com.kipi.launchd-health": "only names these commands",
    "com.kipi.run-limits": "only names these commands",
    "com.chief.livegate": "only names these commands",
    "com.chief.hands": "a screen helper outside every repo; launchd starts it again",
    "com.ask.linear-project-updates": "only names these commands",
    "com.kipi.fleet-full-suite-scan": "changes no repo, replaces its report whole",
    "com.kipi.linear-alert-triage": "changes no repo, only Linear and its state",
    "com.kipi.linear-dor": "changes no repo, only Linear and its state",
    "com.kipi.linear-not-done-reopen": "changes no repo, only Linear and its state",
    "com.kipi.new-setup-check": "changes no repo, only its state",
    "com.kipi.review-outcome-watch": "changes no repo, only its state",
    "com.kipi.stall-check": "changes no repo, only its state",
    "io.askconsulting.ask-sameness": "changes no repo, replaces its report",
}
# In a list the common words count only after a "git" on the same line: "add" and "checkout"
# alone named four jobs of 129 that touch no repo (2026-12-24).
_GIT_VERBS = (r"commit|push|pull|add|rm|mv|merge|rebase|reset|checkout|switch|restore|stash|clean|cherry-pick"
              r"|worktree")
_REPO_WRITE = re.compile(
    rf"\bgit\b[^\n|;]*\s(?!worktree\s+list)({_GIT_VERBS})\b"
    rf"|(?i:git)[^\n]*[\"']({_GIT_VERBS})[\"']"
    r"|[\"'](commit|push|merge|worktree)[\"']\s*[,\])]|\brsync\s+-")
_SCRIPT = re.compile(r"[\w./-]+\.(?:py|sh)\b")
KEEP_RUNS = 50              # run lengths kept per job
MIN_RUNS = 5                # fewer than this is no history
NO_HISTORY_S = 4 * 3600     # the limit until a job has a history
FLOOR_S = 30 * 60           # no job is judged before this
HARD_S = 6 * 3600           # a busy run past max(this, 4 limits) ends too
IDLE_S = 10 * 60            # this long with no processor time is sitting
STALE_CHECK_S = 15 * 60     # a longer gap between checks (Mac asleep) proves nothing
NO_ANSWER_MAX = 3           # an always-on job misses this many checks in a row
PASS_LIMIT_S = 240          # this check's own limit
_RAN = re.compile(r"^(\S+ \S+) \(gui/\d+/(\S+) \[(\d+)\]\) .*exited due to (.+), ran for (\d+)ms")


class PassLimit(BaseException):
    """This check's own limit. No Exception and no OSError on purpose: as a TimeoutError it
    was read as one more missed answer of the job being asked (ASK-6847)."""


def _seconds(text):
    """ps's etime and time columns, [[dd-]hh:]mm:ss[.ss], as seconds."""
    days, _, clock = text.rpartition("-")
    total = 0.0
    for part in clock.split(":"):
        total = total * 60 + float(part)
    return total + int(days or 0) * 86400


def processes():
    """{pid: {ppid, age, cpu, args}} for every process now."""
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,etime=,time=,args="],
                         capture_output=True, text=True, errors="replace", timeout=30).stdout
    table = {}
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 4:
            table[int(parts[0])] = {"ppid": int(parts[1]), "age": _seconds(parts[2]),
                                    "cpu": _seconds(parts[3]), "args": parts[4] if len(parts) > 4 else ""}
    return table


def run_tree(pid, table):
    """`pid` and every process under it."""
    tree, grew = {pid}, True
    while grew:
        more = {p for p, row in table.items() if row["ppid"] in tree} - tree
        tree |= more
        grew = bool(more)
    return tree & set(table)


def live_jobs():
    """{label: pid} for every loaded job that is running now."""
    out = subprocess.run(["launchctl", "list"], capture_output=True, text=True, timeout=30).stdout
    rows = (line.split("\t") for line in out.splitlines()[1:])
    return {r[2]: int(r[0]) for r in rows if len(r) >= 3 and r[0].isdigit()}


def own_jobs():
    """{label: keep_alive} for the installed jobs that are OURS, so nothing else is
    ever ended: a watched family, or a program under this user's project or state
    folders. Not the watched list alone: com.learned, whose hung filing step started
    this, is in no watched family."""
    import plistlib

    watched, ignored = load_watched_prefixes(), load_ignored_prefixes()
    roots = tuple(str(Path.home() / d) + "/" for d in ("projects", ".config", ".local"))
    jobs = {}
    for path in sorted(LAUNCH_AGENTS.glob("*.plist")):
        try:
            plist = plistlib.loads(path.read_bytes())
        except Exception:  # noqa: BLE001 - one unreadable plist hides one job, not all
            print(f"run limits: cannot read {path.name}", file=sys.stderr)
            continue
        label = str(plist.get("Label") or path.stem)
        program = " ".join(map(str, [plist.get("Program") or "", *(plist.get("ProgramArguments") or [])]))
        if label.startswith(watched) or (not label.startswith(ignored) and any(r in program for r in roots)):
            jobs[label] = bool(plist.get("KeepAlive"))
    return jobs


def writes_repos(plist):
    """True when this job's own program changes a git repo, False when it does not, None
    when no program could be read. It reads the program the plist starts and what a shell
    wrapper starts, not every script those name: that marked half the fleet (2026-12-23)."""
    def named(text, bases):
        text = re.sub(r"\$\w+|\$\{\w+\}", "", text)  # "$HERE/x.py" is x.py next to the wrapper
        names = {n.lstrip("/") for n in _SCRIPT.findall(text)}
        tries = [Path("/") / n for n in names] + [Path(b) / n for b in bases for n in names]
        return {p for p in tries if p.is_file() and p.name != "kipi-job-pinned.sh"}

    def code(path):
        lines = path.read_text(errors="replace").splitlines()
        return "\n".join(line for line in lines if not line.lstrip().startswith("#"))

    command = " ".join(map(str, plist.get("ProgramArguments") or []))
    if _REPO_WRITE.search(command):
        return True
    command = re.sub(r"-m ([\w.]+)", lambda m: m.group(1).replace(".", "/") + ".py", command)
    bases = [plist.get("WorkingDirectory") or "/"]
    bases += [str(p) for n in _SCRIPT.findall(command) for p in Path(n).parents if str(p) not in (".", "/")]
    first = named(command, bases)
    if not first:
        return None
    second = {q for p in first if p.suffix == ".sh" for q in named(code(p), [str(b) for b in p.parents])}
    return any(_REPO_WRITE.search(code(p)) for p in first | second)


def unsorted_jobs(jobs):
    """{label: why} for a job that writes into repos, or whose program cannot be read, and
    is on neither list. It is not ended until Sana sorts it, and every run says so."""
    import plistlib

    found = {}
    for path in sorted(LAUNCH_AGENTS.glob("*.plist")):
        try:
            plist = plistlib.loads(path.read_bytes())
            label = str(plist.get("Label") or path.stem)
            if label not in jobs or label in NEVER_END or label in MAY_END:
                continue
            writes = writes_repos(plist)
        except Exception:  # noqa: BLE001 - unreadable is unknown, never safe
            label, writes = path.stem, None
        if label in jobs and writes is not False:
            found[label] = "writes into repos" if writes else "has a program this check cannot read"
    return found


def harvest_runs(state, jobs):
    """Copy finished run lengths out of launchd's log, which keeps about two hours.
    Only a run that exited by itself teaches a normal length; a signalled one does not."""
    seen = newest = state.get("seen", "")
    for path in (Path(f"{LAUNCHD_LOG}.2"), Path(f"{LAUNCHD_LOG}.1"), LAUNCHD_LOG):
        try:
            lines = path.read_text(errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            if line[:26] <= seen or "ran for" not in line:
                continue
            m = _RAN.match(line)
            if not m or m.group(2) not in jobs:
                continue
            at, label, pid, how, ms = m.groups()
            newest = max(newest, at)
            state["last_exit"][label] = int(pid)
            if how.startswith("exit("):
                runs = state["runs"].setdefault(label, [])
                runs.append(round(int(ms) / 1000, 1))
                del runs[:-KEEP_RUNS]
    state["seen"] = newest


def limit_for(runs):
    """Five times this job's own 95th percentile run, never under FLOOR_S."""
    if len(runs) < MIN_RUNS:
        return NO_HISTORY_S
    ordered = sorted(runs)
    return max(FLOOR_S, 5 * ordered[-(-len(ordered) * 95 // 100) - 1])


def sitting_for(watch, pid, tree, cpu, now):
    """(seconds this run has sat, its new watch row). A new process or any
    processor time restarts the count, and so does a gap in the checks."""
    same = (watch and watch["pid"] == pid and watch["tree"] == sorted(tree)
            and abs(cpu - watch["cpu"]) < 0.1 and now - watch["at"] <= STALE_CHECK_S)
    if same:
        return now - watch["since"], {**watch, "at": now}
    return 0, {"pid": pid, "tree": sorted(tree), "cpu": cpu, "since": now, "at": now}


def why_end(age, limit, sat):
    """The reason to end a run, or None."""
    if age <= limit:
        return None
    if sat >= IDLE_S:
        return f"no processor time for {sat / 60:.0f} min"
    if age > max(HARD_S, 4 * limit):
        return "still busy far past its limit"
    return None


def _lsof(pids, *flags):
    out = subprocess.run(["lsof", "-nP", *flags, "-a", "-p", ",".join(map(str, pids)), "-F", "n"],
                         capture_output=True, text=True, errors="replace", timeout=20).stdout
    return [line[1:] for line in out.splitlines() if line.startswith("n")]


def answers(pid):
    """An always-on job's sign of life: one empty request to its own socket gets a
    reply. None when it has no socket to ask. Connecting proves nothing, because the
    kernel accepts for a hung server too."""
    import socket

    paths = [n for n in _lsof([pid], "-U") if n.startswith("/")]
    if not paths:
        return None
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(20)
        try:
            s.connect(paths[0])
            s.sendall(b"{}\n")
            return bool(s.recv(1))
        except OSError:
            return False


def waited_on(tree, table):
    """What the run sat on, by name only: its last programs, open locks and
    connections. Never the arguments, which can carry a token."""
    leaves = sorted(p for p in tree if not any(table[q]["ppid"] == p for q in tree))
    names = []
    for pid in leaves:
        words = table[pid]["args"].split()
        script = next((w for w in words[1:4] if w.endswith((".py", ".sh"))), words[0] if words else "?")
        names.append(os.path.basename(script))
    try:
        held = _lsof(leaves)
    except (OSError, subprocess.TimeoutExpired):
        held = []
    names += [f"lock {os.path.basename(n)}" for n in held if n.endswith(".lock")]
    names += [f"network {n.split('->')[1]}" for n in held if "->" in n and ":" in n.split("->")[1]]
    return ", ".join(dict.fromkeys(names)) or "unknown"


def may_end(label):
    try:
        lines = END_FILE.read_text().splitlines()
    except OSError:
        return False
    named = {line.split("#", 1)[0].strip() for line in lines}
    return label in named or "*" in named


def end_mark(label):
    """The file end_run writes a run's pid into once that run took our signal."""
    return RUN_DIR / f"signalled-{label}"


def marked(label):
    """The pid of the last run of this job that we signalled, or None."""
    try:
        return int(end_mark(label).read_text())
    except (OSError, ValueError):
        return None


def end_job(label, pid):
    """End the whole run through the one shared helper. True when it is gone."""
    if live_jobs().get(label) != pid:
        return False  # it finished while we looked: never signal a reused pid
    subprocess.run(["/bin/bash", "-c", '. "$1"; end_run "$2" 5 "$3"', "end-run",
                    str(HERE / "env-failure-lib.sh"), str(pid), str(end_mark(label))], timeout=60)
    return pid not in processes()


def ended_by_limit(label):
    """True while this job's newest finished run is one we signalled. Such an exit
    is not a job failure, so neither detector files a ticket for it (the other reader
    is fleet-health-daily.detect_failing_jobs). It reads launchd's log itself and saves
    nothing, so an end that was cut short is settled here and not only at the next pass."""
    state = load_run_state()
    harvest_runs(state, {label})
    pid = marked(label)
    return pid is not None and state["last_exit"].get(label) == pid


def load_run_state():
    try:
        state = json.loads((RUN_DIR / "state.json").read_text())
    except (OSError, ValueError):
        state = {}
    for key in ("runs", "last_exit", "watch", "told", "sat"):
        if not isinstance(state.get(key), dict):
            state[key] = {}
    return state


def check_job(label, pid, keep_alive, state, table, now):
    """(reason to end this run or None, its limit)."""
    runs = state["runs"].get(label, [])
    limit = limit_for(runs)
    tree = run_tree(pid, table)
    old = state["watch"].get(label)
    sat, row = sitting_for(old, pid, tree, sum(table[p]["cpu"] for p in tree), now)
    state["watch"][label] = row
    # The longest any real run of this job sat: the evidence for or against IDLE_S.
    state["sat"][label] = max(round(sat), state["sat"].get(label, 0))
    if keep_alive:
        # Never its age: five quick crashes would time a healthy idle server (PR 1601 round 1),
        # and a listener that polls all day would pass the far limit (its second reader). With no
        # socket to ask, a look is missed when the job used no processor time for IDLE_S; the 15
        # listeners sat 304 s at most (2026-12-23). One look where lsof finds no socket is one
        # miss at most. Misses count for one process only, and only looks that follow each other.
        alive = answers(pid)
        if alive is None:
            alive = sat < IDLE_S
        follows = old and old["pid"] == pid and now - old["at"] <= STALE_CHECK_S
        row["missed"] = 0 if alive else (old.get("missed", 0) if follows else 0) + 1
        return (f"no sign of life {row['missed']} times in a row" if row["missed"] >= NO_ANSWER_MAX else None), limit
    return why_end(table[pid]["age"], limit, sat), limit


def run_limits(dry_run, now=None):
    """One pass over our running jobs. Returns its lines. Dry writes no file, so no lock."""
    import fcntl

    now = time.time() if now is None else now
    if dry_run:
        return _one_pass(True, now)
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    with open(RUN_DIR / "pass.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("run limits: another pass is running")
            return []
        ENDED_LOG.touch()  # its reader calls a missing file unreadable, and says so every two hours
        return _one_pass(False, now)


def _one_pass(dry_run, now):
    def save():
        if not dry_run:
            tmp = RUN_DIR / "state.json.tmp"
            tmp.write_text(json.dumps(state))
            os.replace(tmp, RUN_DIR / "state.json")

    def end(label, pid):
        if not end_job(label, pid):
            return "could not end"
        state["last_exit"][label] = pid
        return "ended"

    jobs, state = own_jobs(), load_run_state()
    harvest_runs(state, jobs)
    never = {**unsorted_jobs(jobs), **NEVER_END}
    for label in sorted(never.keys() - NEVER_END.keys()):
        print(f"run limits: NOT SORTED {label} {never[label]} and is on neither list, so it is never ended. "
              f"Sana adds it to NEVER_END or MAY_END")
    live, table, lines = live_jobs(), processes(), []
    state["watch"] = {k: v for k, v in state["watch"].items() if k in live}
    for label in () if dry_run else jobs:  # a later run finished: its pid may come round again
        if marked(label) not in (None, live.get(label), state["last_exit"].get(label)):
            end_mark(label).unlink()
    for label, pid in sorted(live.items()):
        if label not in jobs or pid not in table or os.getpid() in run_tree(pid, table):
            continue
        try:
            why, limit = check_job(label, pid, jobs[label], state, table, now)
            if not why:
                continue
            held = waited_on(run_tree(pid, table), table)
            if label in never:
                why += f"; never ended because it {never[label]}"
                done = "kept"
            elif dry_run or not may_end(label):
                done = "would end"
            else:
                done = end(label, pid)
        except Exception as exc:  # noqa: BLE001 - one job never stops the rest
            print(f"run limits: {label} not checked: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        line = (f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now))} {done} {label} after "
                f"{table[pid]['age'] / 60:.0f} min (limit {limit / 60:.0f}): {why}; waited on: {held}")
        print(line)
        lines.append(line)
        if done == "ended":
            state["watch"].pop(label, None)
        if not dry_run and state["told"].get(label) != [pid, done]:  # one line per run
            state["told"][label] = [pid, done]
            with open(ENDED_LOG, "a", encoding="utf-8") as log:
                log.write(line + "\n")
    save()
    print(f"run limits: {len(live.keys() & jobs.keys())} running, {len(lines)} over")
    return lines


def bounded_run_limits(dry_run):
    """run_limits under its own limit, so the check for hangs cannot hang."""
    import signal

    def stop(_sig, _frame):
        raise PassLimit(f"the run-limit check passed its own {PASS_LIMIT_S}s limit")

    signal.signal(signal.SIGALRM, stop)
    signal.alarm(PASS_LIMIT_S)
    try:
        run_limits(dry_run)
    except (Exception, PassLimit):  # noqa: BLE001 - a watchdog exits 0 and says why
        traceback.print_exc()
    finally:
        signal.alarm(0)


def main(argv, limits=None):
    """Always returns 0 -- a watchdog must never report itself as the failing job.

    Scar (ASK-181 review): this used to be `try: run(...) finally: sys.exit(0)`.
    `sys.exit` in the finally supersedes a propagating exception, so an unhandled
    crash printed NOTHING and launchd recorded SUCCESS. Exiting 0 is the contract;
    exiting 0 SILENTLY is the watchdog dying the same silent death it exists to
    catch. Catch, print the traceback, then exit 0."""
    limits_only = argv[:1] == ["--run-limits"]
    mode, unrecognized = parse_mode(argv[1:] if limits_only else argv)
    if mode == "refuse":
        print(f"unrecognized flag(s): {' '.join(unrecognized)} -- refusing to run. "
              f"Dry: {' / '.join(DRY_FLAGS)}. Live: no flags at all.", file=sys.stderr)
        return 0
    # `limits` is handed in by the command line alone: a test that imports this file and
    # calls main([]) must never end a real job.
    # Here too, not only in com.kipi.run-limits: a hung run of that job is ended by
    # this one, and the detectors below then read a fresh record of what was ended.
    if limits:
        limits(mode == "dry")
    if limits_only:
        return 0
    try:
        run(mode == "dry")
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], limits=bounded_run_limits))
