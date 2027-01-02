#!/usr/bin/env python3
"""model_route.py -- the one reader of q-system/.q-system/model-routing.json (ASK-4013).

Which model a fleet job runs on is DATA, with the evidence beside each row. This
module classifies a ticket or a PR from things code can read (repo, changed or
DoR-named files, ticket text) and returns the model the table gives that class.

    model_route.py pick --job worker --issue ASK-123 [--repo SLUG] [--tree PATH]
    model_route.py pick --job review --files-from FILE [--repo SLUG]
    model_route.py pick --job second-runner
    model_route.py classify --files a.py b.sh [--repo SLUG] [--text "..."]
    model_route.py pick --job worker --seat claude ...   (the Claude class row, never a route)
    model_route.py review-door --model bedrock:<id> [--files-from F] [--diff-from D]... [--root T]
                                                         (exit 0 allowed, 2 refused with the reason)
    model_route.py bedrock                               (prints "<profile> <region>")
    model_route.py codex-home primary|secondary          (prints the expanded login dir)
    model_route.py seat ask|look|result --link L [--model M] [--rc N] [--why TEXT]
                                                         (ASK-3829, exit 77 when ask|look skips)

ROUTES (RULE-2026-12-19-ROUTE, ASK-7393). A job with a row under `routes.jobs`
prints that route from the CLI `pick`, not its Claude class row: a build seat
prints one provider-qualified id (`bedrock:us.amazon.ergo-1.0`), the review job
prints its chain, one link per line. `--seat claude` asks for the class row and
is what the degraded reviewer uses. The Python `pick()` stays the Claude seat:
its callers are the writer jobs (triage, DoR), which the ruling keeps on Claude.
A marked review trial routes normal changes only while its independent miss count is live (ASK-3829).
The review job forks on its files (needs_tools): any code gives `chain`, a
text-only list gives `text_chain`, no list gives `chain`.
Why the CLI and not a new verb: every build and review call site already calls
`pick`, so a caller nobody remembered to migrate lands on the route, and a
`bedrock:` id handed to `claude --model` fails loudly instead of billing Claude.

`pick` always prints one model id and exits 0. Every failure (unreadable table,
Linear unreachable, no file list) resolves to the table's Opus default and says
why on stderr. Why fail toward Opus: the founder's stated risk is code quality on
PRs and tickets, so the cheap model is the one a row has to earn, never the one a
broken read lands on.

Why one reader: before this, three call sites each carried a literal and the
worker's main run named none, so its model was whatever its parent exported.
test_model_routing.py fails when a governed site names a model again.
"""
from __future__ import annotations

import argparse
import fcntl
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TABLE = HERE.parent / "model-routing.json"
# Last-resort id when the table itself cannot be read. It is the table's own
# default today; test_model_routing.py pins that the two agree.
FLOOR = "claude-opus-5"
# ASK-4617: a worker suite with no aws stand-in ran the real Kimi 7 times a run. This is
# both profile and region: `aws` stops at the unknown profile, `opencode` goes on without
# one and stops at the region, whose host does not exist. Stand-ins ignore the name.
TEST_ACCOUNT = "kipi-test-run"
SEAT_SKIP_SECONDS = 1800  # One failed call per seat per 30 minutes (ASK-3829).

CODE_EXT = re.compile(r"\.(py|sh|bash|js|mjs|ts|tsx|go|rb)$")
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__)/|(^|/)test[_-][^/]*$|_test\.py$")


def load(table_path: Path | None = None) -> dict:
    return json.loads(Path(table_path or TABLE).read_text())


def _say(msg: str) -> None:
    print(f"model_route: {msg}", file=sys.stderr)


def _load_script(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _in_a_test_run() -> bool:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return True
    try:
        mod = _load_script("alert_to_linear_test_detector", "alert-to-linear.py")
    except Exception:
        # A copy without its neighbours is a fixture, so choose the dead account.
        return True
    answer = mod._test_above()[0]
    if answer == "test":
        return True
    if answer == "no":
        return False
    # An unknown is not a no (PR 1787 review). ps was read three times by now, so one
    # failure does not cost a real build its account.
    _say("cannot tell whether a test runs above; no real AWS account is handed out")
    return True


def seat_outcome(rc: int, why: str) -> str:
    """"down" for an outage of the seat, "up" when it answered, "" when this call cannot tell.

    Only an outage closes a seat: Kimi refusing its own build, or a prompt too long for one
    model, says nothing about the next review (ASK-3829)."""
    if rc == 0:
        return "up"
    if rc not in (2, 75, 76, 77, 124, 137, 143) and re.match(r"^([0-9TZ:.-]+ )?ERROR\b", why, re.I):
        one_prompt = r"context window|too long|too large|flagged|invalid_prompt|request is not valid|rejected this prompt"
        return "up" if re.search(one_prompt, why, re.I) else "down"
    if rc == 75:
        if "cut short after" in why:
            return "up"
        if "did not answer a probe" in why:
            return "down"
        if ("did not answer: converse exited" in why and "ValidationException" not in why
                and "request is not valid" not in why):
            return "down"
    return ""


def seat_memory(verb: str, link: str, model: str = "", rc: int = 0, why: str = "") -> str:
    """The reason to skip `link`, or "". The one writer of seats-down.json (ASK-3829).

    From 12-19 to 12-27 dead seats were called again 1,908 times, once a round. Now the first
    failure writes the reason, everyone skips for 30 minutes, and then one `ask` probes. `look`
    is for a caller that never reports a result, so it may not take the probe. A test that names
    no state folder touches nothing: a stub's failure would close the real seat."""
    if os.environ.get("KIPI_SEAT_MEMORY") == "0" or (not os.environ.get("KIPI_STATE_DIR") and _in_a_test_run()):
        return ""
    folder = Path(os.environ.get("KIPI_STATE_DIR") or Path.home() / ".config/kipi")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "seats-down.json"
    with (folder / "seats-down.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            rows = json.loads(path.read_text())
            if not isinstance(rows, dict):
                rows = {}
        except (OSError, ValueError):
            rows = {}
        # A refused model name has a row of its own: in one slot per login the worker's refused
        # default and the reviewer's refused model erased each other (review of PR 1830).
        by_model, now = f"{link} {model}", time.time()
        if verb in ("ask", "look"):
            stale = []
            for key in (link, by_model):
                old = rows.get(key)
                if not isinstance(old, dict) or not old or (old.get("model") and old["model"] != model):
                    continue
                last = max(old.get("at") or 0, old.get("probe_at") or 0)
                if 0 <= now - last < SEAT_SKIP_SECONDS:
                    since = time.strftime("%H:%M", time.localtime(old.get("since") or now))
                    return f"down since {since}: {old.get('reason', '')}"
                stale.append(old)
            if verb == "look" or not stale:
                return ""
            for old in stale:
                old["probe_at"] = now  # The lock lets one stale caller probe (ASK-3829).
        else:
            outcome = seat_outcome(rc, why)
            if outcome == "up":
                mine = [k for k in (link, by_model) if isinstance(rows.get(k), dict) and rows[k].get("model") in ("", None, model)]
                if not mine:
                    return ""
                for key in mine:
                    rows.pop(key)
            elif outcome == "down":
                # A model name this login does not serve says nothing about its other models.
                named = model and link.startswith("codex:") and re.search(r"model is not supported|model_not_found|model.{0,60}does not exist", why, re.I)
                old = rows.get(by_model if named else link)
                since = old.get("since") if isinstance(old, dict) else None
                rows[by_model if named else link] = {"reason": why[:240], "since": since or now, "at": now,
                                                     "probe_at": None, "model": model if named else ""}
            else:
                return ""
        with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as tmp:
            json.dump(rows, tmp)
        os.replace(tmp.name, path)
    return ""


def dor_files(description: str) -> list:
    """Backticked paths on the DoR's Files field, in order. [] when there is none.

    linear-route.py's parser, not a second one (PR #664 round 1, minor): the first
    cut here needed a bullet before the next field, so on a bare-field DoR it read
    on into **Not doing:** and routed a ticket by the paths it must not touch."""
    return _load_script("linear_route", "linear-route.py").dor_file_paths(description or "")


_PROJECT_REF = re.compile(r"\$\{?CLAUDE_PROJECT_DIR\}?\"?/([\w./-]+\.(?:py|sh))")
_PLUGIN_REF = re.compile(r"\$\{?CLAUDE_PLUGIN_ROOT\}?\"?/([\w./-]+\.(?:py|sh))")


def _commands(node):
    if isinstance(node, dict):
        if isinstance(node.get("command"), str):
            yield node["command"]
        for v in node.values():
            yield from _commands(v)
    elif isinstance(node, list):
        for v in node:
            yield from _commands(v)


def wired_hooks(root) -> set:
    """Repo-relative paths of every script a hook config in `root` runs.

    From the configs, not from names (PR #664 round 1, major): this repo names
    its enforcement hooks *-lint.py, *-check.py, *-door.py, and a name matcher
    missed 38 of the 50 that .claude/settings.json wires."""
    root = Path(root)
    out = set()
    # settings-template.json too (PR #664 round 2, minor): it is what instances
    # install, so a hook wired only there is still a hook the fleet runs.
    cfgs = [(root / ".claude" / "settings.json", None), (root / "settings-template.json", None)]
    cfgs += [(p, p.parent.parent) for p in sorted(root.glob("plugins/*/hooks/hooks.json"))]
    for cfg, plugin in cfgs:
        try:
            data = json.loads(cfg.read_text())
        except (OSError, ValueError):
            continue
        for cmd in _commands(data.get("hooks", data)):
            out.update(_PROJECT_REF.findall(cmd))
            if plugin is not None:
                out.update(str((plugin / m).relative_to(root)) for m in _PLUGIN_REF.findall(cmd))
    return out


def classify(repo: str = "", files=(), text: str = "", table: dict | None = None,
             hooks: set | None = None) -> str:
    """The first class, in the table's risk order, whose rule matches.

    `hooks` is the set of scripts the repo's hook configs run (wired_hooks); a
    change to any of them is a guard change whatever the file is called."""
    t = table or load()
    files = [f for f in files if f]
    if not files:
        return "unknown"
    if hooks is None:
        hooks = wired_hooks(HERE.parents[2])
    code = [f for f in files if CODE_EXT.search(f) and not TEST_PATH.search(f)]
    for c in t["classes"]:
        rule = c["match"]
        if rule.get("wired_hooks") and any(f in hooks for f in files):
            return c["name"]
        if "path" in rule and any(re.search(rule["path"], f) for f in files):
            return c["name"]
        if "code_basename" in rule and any(re.search(rule["code_basename"], Path(f).name)
                                           for f in files if CODE_EXT.search(f)):
            return c["name"]
        if "text" in rule and re.search(rule["text"], text or "", re.I):
            return c["name"]
        if "repo" in rule and repo in rule["repo"]:
            return c["name"]
        if "code_files" in rule:
            lo, hi = rule["code_files"]
            if lo <= len(code) <= hi:
                return c["name"]
        if "all" in rule and all(re.search(rule["all"], f) for f in files):
            return c["name"]
    return "unknown"


# A DIFF THAT ADDS DECISION LOGIC IS NOT SMALL, WHATEVER ITS LINE COUNT (ASK-6627, lean ruling
# 2026-12-08). Line count alone sends a 6-line new guard to the cheap model. These tokens on an
# ADDED line mean a new branch, loop, function or boolean join, so the class keeps its own row.
_LOGIC = re.compile(r"^[+-]\s*(def |class |function |if\b|elif\b|else\b|case\b|while\b|for\b|try\b|except\b|"
                    r"trap\b|\w+\(\)\s*\{)|&&|\|\||\bassert\b|\bthen\b")


def small_diff(diff_text: str, max_lines: int) -> bool:
    """True when the diff changes at most `max_lines` lines and adds or removes no decision logic."""
    changed = [l for l in diff_text.splitlines()
               if l[:1] in "+-" and not l.startswith(("+++", "---"))]
    if not changed or len(changed) > max_lines:
        return False
    # REMOVED lines count too (PR #1055 review, major): a diff that deletes a guard or an assert
    # adds no line, and the weakening of enforcement is the riskiest small change of all.
    return not any(_LOGIC.search(l) for l in changed)


def size_route(job: str, cls: str, diff_text: str, t: dict) -> str | None:
    """The job's small-diff model, or None when this class or diff does not qualify.

    The row is an ORDINARY table row, so RULE-2026-11-13-B holds it: it may name a non-Opus
    model only with a quality receipt for it (test_model_routing.py). Today it names Opus, so
    this path routes nothing off Opus until a both-models receipt exists."""
    spec = (t.get("jobs", {}).get(job) or {}).get("small_diff")
    if not spec or cls not in (spec.get("classes") or []):
        return None
    if not small_diff(diff_text or "", int(spec.get("max_changed_lines", 30))):
        return None
    return spec["model"]


# THE TRIAL (ASK-3829 S5). The kinds stand here too, so an edit of the row cannot let a risky one in.
NORMAL_KINDS = ("single-code-file", "multi-code-file", "test-only", "config-data", "docs-text")
TRIAL_KEYS = ("model", "start", "source", "undo", "kinds", "repos", "max_misses", "window_merges", "max_count_age_days")


def review_trial(job, files, repo, diff_text, t, hooks=None, state=None, now=None) -> tuple:
    """(model, reason), or (None, reason) and the class row stands. Anything unknown is a refusal.

    Stricter than the class row: a review has no ticket text, so a lock change shows only in the
    diff, and so does the old name of a renamed guard. A trial nobody counts does not run."""
    try:
        now = time.time() if now is None else now
        row = ((t.get("jobs") or {}).get(job) or {}).get("trial")
        if not isinstance(row, dict) or not all(row.get(k) for k in TRIAL_KEYS):
            return None, "review trial row is incomplete"
        if repo not in row["repos"]:
            return None, "review trial does not cover this repo"
        if not files or not diff_text:
            return None, "review trial class is unknown"
        # A later round's diff holds only its new commits. What round one changed is unknown then:
        # a lock, or the old name of a guard (review of PR 1851).
        if not set(files) <= set(diff_paths(diff_text)):
            return None, "review trial sees only a part of the change in the diff"
        names = list(files) + diff_paths(diff_text)
        if any(n.endswith(" (unread)") for n in names):
            return None, "review trial cannot read a diff path"
        words = "\n".join(l for l in diff_text.splitlines() if l[:1] in "+-" and not l.startswith(("+++", "---")))
        cls = classify(repo, names, words, t, hooks)
        if cls not in NORMAL_KINDS or cls not in row["kinds"]:
            return None, f"review trial refuses class {cls}"
        if _load_script("review_tier", "review-tier.py").risk_classes(names):
            return None, "review trial change needs two different models"
        folder = Path(state or os.environ.get("KIPI_STATE_DIR") or Path.home() / ".local/state/kipi")
        count = json.loads((folder / "review-trial.json").read_text())
        stamp = count.get("counted_at") if isinstance(count, dict) else None
        age = now - stamp if isinstance(stamp, (int, float)) and not isinstance(stamp, bool) else float("inf")
        if (not isinstance(count, dict) or count.get("start") != row["start"] or count.get("off") is not False
                or not -60 <= age <= row["max_count_age_days"] * 86400):
            return None, "review trial has no live count"
        return row["model"], f"review trial {row['start']} is live"
    except Exception as exc:  # A trial that cannot check every door stays on Opus (ASK-3829).
        return None, f"review trial refused ({type(exc).__name__}: {exc})"


def pick(job: str, cls: str = "*", table_path: Path | None = None) -> str:
    try:
        t = load(table_path)
    except (OSError, ValueError) as exc:
        _say(f"table unreadable ({exc}); using {FLOOR}")
        return FLOOR
    spec = t.get("jobs", {}).get(job)
    if spec is None:
        _say(f"no job {job!r} in the table; using the default")
        return t["default"]
    rows = spec.get("classes")
    if rows is None:
        return spec["model"]
    row = rows.get(cls) or rows.get("unknown")
    return row["model"] if row else t["default"]


def route(job: str, table_path: Path | None = None):
    """The routes row for `job` (RULE-2026-12-19-ROUTE), or None when the job has none.

    None also when the table cannot be read: the caller then takes the Claude seat,
    which is the pre-route behaviour, and says so. A broken table is not a reason to
    guess a provider."""
    try:
        t = load(table_path)
    except (OSError, ValueError):
        return None
    return ((t.get("routes") or {}).get("jobs") or {}).get(job)


def route_text(row: dict) -> str:
    """What the CLI prints for a routes row: the build id, or the review chain one per line."""
    if row.get("build"):
        return row["build"]
    return "\n".join(row.get("chain") or [])


# DOES THIS REVIEW NEED TOOLS (ASK-7844, founder 2026-12-22). Kimi and Ergo answer through
# Bedrock Converse and cannot run or open anything, and 425 reviews of 2026-12-21/22 went to
# one of them, code changes included. So the changed paths decide, in code, before any call.
TEST_INPUT_DIRS = {"test", "tests", "fixtures"}


def is_text_path(path: str) -> bool:
    """Prose by review-tier.py's own suffix list, and not test input. Anything else is code."""
    p = Path(path)
    return (p.suffix.lower() in _load_script("review_tier", "review-tier.py").DOC_SUFFIX
            and not TEST_INPUT_DIRS & set(p.parts[:-1]))


def needs_tools(paths) -> bool:
    """True unless every path is text. No path at all is True: an unread list is not a text list."""
    paths = [p for p in paths if p]
    if not paths:
        return True
    try:
        return not all(is_text_path(p) for p in paths)
    except Exception as exc:  # noqa: BLE001 -- no classifier means the seat that can check
        _say(f"cannot classify the files ({type(exc).__name__}: {exc}); the review needs tools")
        return True


def seat_has_tools(link: str, table: dict) -> bool:
    """Only a seat whose row says `tools: true`, or one whose test receipt passes the bar.
    A missing row, field or receipt is a seat with none."""
    row = ((table.get("routes") or {}).get("seats") or {}).get(link) or {}
    if row.get("tools") == "receipt":
        return not receipt_short_of_bar(link, row)
    return row.get("tools") is True


def receipt_short_of_bar(link: str, row: dict) -> str:
    """Why this seat's test does not make it a seat for code, or "" when it does (ASK-7844).

    The counts are added up here from one row per past review. The receipt holds no verdict of
    its own, so nothing in it says "passed"."""
    bar = row.get("bar") or {}
    try:
        rec = json.loads((TABLE.parent / row["receipt"]).read_text())
        rows = {r["pr"]: r for r in rec["reviews"]}.values()
        got = {"true_majors": sum(r["true_majors"] for r in rows),
               "refused_for_a_true_reason": sum(1 for r in rows if r["verdict"] == "REQUEST CHANGES" and r["true_majors"]),
               "usable": sum(1 for r in rows if r["usable"] is True)}
        false = sum(r["false_majors"] for r in rows)
        if rec["seat"] != link:
            return f"the receipt is for {rec['seat']}"
        for name, n in got.items():
            if n < bar[f"min_{name}"]:
                return f"{name} {n}, the bar is {bar[f'min_{name}']}"
        if false > bar["max_false_majors"]:
            return f"false_majors {false}, the bar is {bar['max_false_majors']}"
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return f"no readable receipt ({type(exc).__name__}: {exc})"
    return ""


def diff_paths(text: str) -> list:
    """Both names of every `diff --git` line, so a rename from code to text counts as code.
    A merge diff (`diff --cc`) and a plain `---`/`+++` pair name their files too.

    A line this cannot split (a quoted name, another prefix) comes back marked unread, which
    has no text suffix, so the caller reads it as code."""
    out = []
    for line in re.findall(r"^diff --git .*$", text, re.M):
        rest = line[len("diff --git "):].rstrip("\r")
        half = (len(rest) - 1) // 2
        two = re.fullmatch(r"a/(\S+) b/(\S+)", rest)
        if two:
            out += two.groups()
        elif rest[:2] == "a/" and rest[half:half + 3] == " b/" and rest[2:half] == rest[half + 3:]:
            out.append(rest[2:half])      # the same name twice, with spaces in it
        else:
            out.append(rest + " (unread)")
    out += re.findall(r"^diff --(?:cc|combined) (.*?)\r?$", text, re.M)
    if not out:
        for pair in re.findall(r"^--- (\S.*?)\r?\n\+\+\+ (\S.*?)\r?$", text, re.M):
            out += [re.sub(r"^[ab]/", "", n.split("\t")[0]) for n in pair if n != "/dev/null"]
    return out


def review_links(row: dict, table: dict, tools: bool) -> list:
    """The links a review may walk. A seat without tools never appears for a job that needs them,
    even when a later edit of the table puts one in `chain`."""
    if tools:
        return [l for l in row.get("chain") or [] if seat_has_tools(l, table)]
    return list(row.get("text_chain") or []) or list(row.get("chain") or [])


def built_by(model: str, root: str, branch: str = "") -> bool | None:
    """True for this model's work, False for another builder, None without a record.
    PR 1111 (2026-12-26): the lane's subject let Kimi approve its own build alone; read the branch's build line too."""
    name = next((n for n in ("kimi", "ergo") if n in model.lower()), "")
    # Seven fleet repos are on master, not main (PR #1622 round 2). With no default branch to
    # ask, the last 50 commits: that can refuse Kimi once too often, never let it in wrongly.
    span = ["-50", "HEAD"]
    for ref in ("origin/main", "origin/HEAD", "origin/master"):
        if subprocess.run(["git", "-C", root, "rev-parse", "-q", "--verify", f"refs/remotes/{ref}^{{commit}}"],
                          capture_output=True).returncode == 0:
            span = [f"refs/remotes/{ref}..HEAD"]
            break
    r = subprocess.run(["git", "-C", root, "log", "--format=%s", *span, "--"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"cannot read who built the change: {r.stderr.strip()[:120]}")
    builders = {n for n in ("kimi", "ergo")
                if any(l.lower().startswith(n + " build edits") for l in r.stdout.splitlines())}
    if not branch:
        branch = subprocess.run(["git", "-C", root, "symbolic-ref", "--short", "-q", "HEAD"],
                                capture_output=True, text=True).stdout.strip()
    url = subprocess.run(["git", "-C", root, "remote", "get-url", "origin"],
                         capture_output=True, text=True).stdout.strip()
    repo = url.rsplit("/", 1)[-1].removesuffix(".git") or "none"
    log = Path(os.environ.get("KIPI_STATE_DIR") or Path.home() / ".config" / "kipi") / "fleet-run.log"
    try:
        lines = log.read_text(errors="replace").splitlines()
    except FileNotFoundError:
        lines = []                      # no log is no record; every other read error stays loud
    for line in lines:
        fields = dict(re.findall(r"(\w+)=(\S+)", line))
        # The log holds the seats' own words too, so only a line that starts as one. A tree with
        # no branch matches none: its build says branch=none, as every other such build does.
        if (branch not in ("", "none") and re.match(r"\S+Z build model=", line) and fields.get("edited") == "1"
                and fields.get("repo") == repo and fields.get("branch") == branch):
            builders.update(n for n in ("kimi", "ergo") if n in fields.get("model", "").lower())
    return (name in builders) if builders else None


def review_door(model: str, files_from, diffs, root: str = "", branch: str = "", early: bool = False) -> tuple:
    """-> (why `model` may not take this review or "", does it get a shell). fleet-run.sh
    review:bedrock. Text only is read without one, as before.

    Every list that is there is joined, so an argument that names a text file cannot hide the
    code in the prompt's own diff."""
    paths = _diff_files(files_from) if files_from else []
    for d in diffs or []:
        if Path(d).is_file():
            paths += diff_paths(Path(d).read_text(errors="replace"))
    ask = "use codex:primary, codex:secondary or claude:seat"
    if not paths:
        return f"no file list: pass --files-from <file>, or {ask}", False
    # Before the text-only exit (PR #1622 round 1): Kimi is the whole chain for text, so there
    # its own work would have had no other reader at all.
    builder = built_by(model, root, branch) if root else False
    if builder:
        return f"{model} built this change and may not review it: {ask}", False
    if not needs_tools(paths):
        return "", False
    if root and builder is None and not early:
        return f"no record of who built this change; {model} may not review its code: {ask}", False
    if not seat_has_tools(model, load()):
        return f"{model} has no tools and this change has code: {ask}", False
    if not root:
        return f"{model} needs --root <the tree of the change> to run its tools: {ask}", False
    return "", True


def _issue(ident: str) -> dict:
    """title and description of one issue, read-only, through linear-sync's graphql().

    Through linear-sync and not a URL of its own: the worker's tests point
    KIPI_LINEAR_API_URL at a local fake, and this read must follow them there
    rather than reach the live board from a test."""
    spec = importlib.util.spec_from_file_location("linear_sync", HERE / "linear-sync.py")
    ls = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ls)
    data = ls.graphql("query($id:String!){issue(id:$id){title description}}", {"id": ident})
    return (data.get("data") or data).get("issue") or {}


def _diff_files(path: str) -> list:
    """Changed paths from a unified diff or a plain one-path-per-line list."""
    text = Path(path).read_text(errors="replace")
    return diff_paths(text) or [l.strip() for l in text.splitlines() if l.strip()]


def _job_needs_tools(a) -> bool:
    """The fork for one `pick`: the file list, joined with the names in the diff."""
    try:
        files = _diff_files(a.files_from) if a.files_from else []
        if files and a.diff_from:
            files += diff_paths(Path(a.diff_from).read_text(errors="replace"))
    except OSError as exc:
        _say(f"could not read the changed files ({exc}); the review needs tools")
        return True
    return needs_tools(files)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("pick")
    p.add_argument("--job", required=True)
    p.add_argument("--issue")
    p.add_argument("--repo", default="")
    p.add_argument("--tree", help="the worker's tree, for the client-repo path rule")
    p.add_argument("--files-from")
    p.add_argument("--diff-from", help="unified diff of what this round reads, for the small-diff row")
    # KIPI_ROUTE_SEAT=claude is the suite seam: a test that stubs `claude` as the runner
    # asks for the Claude seat out loud, so no test reaches the door (and Bedrock) by
    # accident. Production never sets it; an unknown value is refused, not ignored.
    p.add_argument("--seat", choices=["route", "claude"],
                   default=os.environ.get("KIPI_ROUTE_SEAT") or "route",
                   help="claude: the Claude class row (the degraded reviewer), never the route")
    p.add_argument("--not-model", default="",
                   help="with --seat claude: the model that already read this head; prints another")
    d = sub.add_parser("review-door")
    d.add_argument("--model", required=True)
    d.add_argument("--files-from")
    d.add_argument("--diff-from", action="append", default=[])
    d.add_argument("--root", default="")
    d.add_argument("--branch", default="")
    d.add_argument("--early", action="store_true")
    sub.add_parser("bedrock")
    f = sub.add_parser("fallback", help="the links a refused build moves to, one per line")
    f.add_argument("--job", required=True)
    h = sub.add_parser("codex-home")
    h.add_argument("name", choices=["primary", "secondary"])
    s = sub.add_parser("seat")
    s.add_argument("action", choices=["ask", "look", "result"])
    s.add_argument("--link", required=True)
    s.add_argument("--model", default="")
    s.add_argument("--rc", type=int, default=0)
    s.add_argument("--why", default="")
    c = sub.add_parser("classify")
    c.add_argument("--files", nargs="*", default=[])
    c.add_argument("--repo", default="")
    c.add_argument("--text", default="")
    a = ap.parse_args(argv)
    if a.verb == "seat":
        try:
            reason = seat_memory(a.action, a.link, a.model, a.rc, a.why)
            if reason:
                print(reason)
            return 77 if reason and a.action != "result" else 0
        except Exception as exc:  # Memory must never stop a seat call (ASK-3829).
            _say(f"seat memory failed ({type(exc).__name__}: {exc}); calling the seat")
            return 0
    if a.verb == "classify":
        print(classify(a.repo, a.files, a.text))
        return 0
    if a.verb == "review-door":
        try:
            why, shell = review_door(a.model, a.files_from, a.diff_from, a.root, a.branch, early=a.early)
        except Exception as exc:  # noqa: BLE001 -- a door that cannot read its input stays shut
            why, shell = f"cannot read the file list ({type(exc).__name__}: {exc})", False
        if why or shell:
            print(why or "shell")
        return 2 if why else 0
    if a.verb == "fallback":
        # Founder 2026-12-21 (ASK-7844): Ergo, then Kimi, then Opus, so a build never
        # fails closed on one refusing model. No row prints nothing: the caller holds.
        links = (route(a.job) or {}).get("fallback") or []
        print("\n".join(l for l in links if isinstance(l, str) and l))
        return 0
    if a.verb in ("bedrock", "codex-home"):
        # Exit 1 with nothing on stdout when the row is missing: the door then refuses
        # loudly. A guessed profile or login dir would bill an account nobody chose.
        try:
            r = load().get("routes") or {}
        except (OSError, ValueError) as exc:
            _say(f"table unreadable ({exc}); no {a.verb} row")
            return 1
        if a.verb == "bedrock":
            b = r.get("bedrock") or {}
            if not (b.get("profile") and b.get("region")):
                _say("no routes.bedrock profile/region in the table")
                return 1
            if _in_a_test_run():
                print(f"{TEST_ACCOUNT} {TEST_ACCOUNT}")
                return 0
            print(f"{b['profile']} {b['region']}")
            return 0
        home = (r.get("codex_homes") or {}).get(a.name)
        if not home:
            _say(f"no routes.codex_homes.{a.name} in the table")
            return 1
        print(str(Path(home).expanduser()))
        return 0
    if a.seat not in ("route", "claude"):
        # argparse never checks a default against choices; a typo must not pick a seat.
        _say(f"KIPI_ROUTE_SEAT={a.seat!r} is not route|claude; using the route")
        a.seat = "route"
    if a.seat == "route":
        row = route(a.job)
        links = route_text(row) if row else ""
        if row and row.get("needs_tools") == "from-diff":
            links = "\n".join(review_links(row, load(), _job_needs_tools(a)))
        if links:
            _say(f"job={a.job} routed (RULE-2026-12-19-ROUTE) -> {links.replace(chr(10), ' > ')}")
            print(links)
            return 0
    try:
        t = load()
    except (OSError, ValueError) as exc:
        _say(f"table unreadable ({exc}); using {FLOOR}")
        print(FLOOR)
        return 0
    if "classes" not in t["jobs"].get(a.job, {}):
        print(pick(a.job))
        return 0
    files, text, repo = [], "", a.repo
    # a tree under an engagement root is a client repo whatever its slug says
    if a.tree and any(m in a.tree for m in t.get("client_path_markers", [])):
        repo = "client-path"
    try:
        if a.files_from:
            files = _diff_files(a.files_from)
        elif a.issue:
            i = _issue(a.issue)
            text = f"{i.get('title') or ''}\n{i.get('description') or ''}"
            files = dor_files(i.get("description") or "")
    except Exception as exc:  # noqa: BLE001 -- any read failure is the Opus default, said aloud
        _say(f"could not read the {'diff' if a.files_from else 'issue'} ({type(exc).__name__}: {exc}); class unknown")
    # the hooks the TARGET repo wires, when the caller names its checkout
    hooks = wired_hooks(a.tree) if a.tree and Path(a.tree).is_dir() else None
    cls = classify(repo, files, text, t, hooks)
    model = pick(a.job, cls)
    diff = ""
    if a.diff_from:
        try:
            diff = Path(a.diff_from).read_text(errors="replace")
            small = size_route(a.job, cls, diff, t)
        except OSError:
            small = None  # an unreadable diff is not small: the class row stands
        if small:
            _say(f"small diff in class {cls}: {model} -> {small}")
            model = small
    # A test that names no state folder must not read the live count.
    if ("trial" in t["jobs"].get(a.job, {}) and a.files_from and a.diff_from
            and (os.environ.get("KIPI_STATE_DIR") or not _in_a_test_run())):
        trial_model, why = review_trial(a.job, files, repo, diff, t, hooks)
        _say(f"review trial -> {trial_model}" if trial_model else why)
        model = trial_model or model
    if a.not_model and a.not_model == model:
        # The second read of a HIGH change must be another model (ASK-7787). With both Codex
        # logins out the first read is Opus, and Kimi no longer stands in for the second one.
        model = (route(a.job) or {}).get("second_claude") or model
    _say(f"job={a.job} class={cls} files={len(files)} -> {model}")
    print(model)
    return 0


if __name__ == "__main__":
    sys.exit(main())
