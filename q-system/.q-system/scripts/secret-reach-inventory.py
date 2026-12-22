#!/usr/bin/env python3
"""What secrets can this process REACH, not what was it granted (ASK-1251).

Tool allowlists enumerate what an agent was granted. Nothing enumerated what is
merely reachable: the agent runs as the founder's uid, so a 0600 key file is
"protected" against every process except the one that matters. Measured
2026-09-04: a Linear write key, the Claude credentials, the CRM send gate and
three exported shell tokens were all readable by the agent's own uid.

This script refreshes that answer instead of leaving it remembered. Three
sources, each reported by NAME only:

- env    the secret-shaped variable names in this process's environment
- shell  variable assignments in the declared shell profiles, and in any
         file they `source` by a literal path (names only)
- file   declared paths, plus secret-named files anywhere under the declared
         scan dirs, up to SCAN_DEPTH levels, skipping git checkouts

What the shell source does NOT see, said here so its silence is read narrowly:
a name built at run time (`eval`, `export "$x"`), a file sourced through a
variable path other than $HOME (reported NOT-SCANNED, never followed), and
anything a login shell loads from outside the declared profiles.

A profile or scan dir that exists but cannot be read is UNREADABLE and turns
the run RED. An absent one is normal: not every machine has every profile.

A file is probed by opening it read-only and closing it. Zero bytes are read.
An env or shell value is never stored past the parse that pulls out its name.
Nothing here may print a value, and test_values_are_never_printed holds that.

Every discovered name must have a row in secret-reach-registry.json saying
whether it is knowledge-only or authority-changing (possession lets the process
send, write, delete, publish or spend). Every authority row must point at a
decision in canonical/decisions.md whose section carries an origin tag and
names the row. The origin-tag vocabulary and the section parser are imported
from decision-origin-tag-lint.py, the owner, never restated here.

Run it from the kipi-system skeleton: the decisions it checks live in the
skeleton's decisions.md, not an instance's. In a checkout with no
instance-registry.json at its root it exits 2 unless --decisions is passed.

A file row carries either an exact `path` or a `glob` of the one shape
`<literal dir>/*`, which classifies everything under that directory (Chromium
profiles, dated ack receipts). A glob over a whole scan dir is refused.
A non-regular file (a FIFO, a socket) is reported `not-regular`, never opened.

`--launchd` is the ASK-7564 job-credential mode. It reads launchd-needs.json
(one row per com.kipi.* and com.chief.* label), resolves every declared need
under a launchd-equivalent environment (HOME, the plist PATH and only the
EnvironmentVariables the plist itself declares), and reports names only:
OK, MISSING, WRONG-IDENTITY, UNCLASSIFIED or UNREADABLE. It never prints a
secret value, an account id, an email local part or a token.

Exit 0: everything discovered is classified and every authority row is bound.
Exit 1: an UNCLASSIFIED name, an UNREADABLE source, or an authority row with no
        bound decision (a decision tagged REJECTED binds nothing). In --launchd
        mode, any red need.
Exit 2: the registry itself is unusable (missing, empty, a bad class, a file
        row with no path, a glob of any other shape), or an instance checkout
        with no --decisions.
"""

import argparse
import datetime
import importlib.util
import json
import os
import pathlib
import plistlib
import posixpath
import re
import shlex
import shutil
import stat
import subprocess
import sys

SCRIPTS = pathlib.Path(__file__).resolve().parent
QROOT = SCRIPTS.parent.parent
DEFAULT_REGISTRY = QROOT / ".q-system" / "secret-reach-registry.json"
DEFAULT_DECISIONS = QROOT / "canonical" / "decisions.md"
DEFAULT_LAUNCHD_REGISTRY = QROOT / ".q-system" / "launchd-needs.json"
DEFAULT_CLAUDE_ACCOUNTS = SCRIPTS.parent / "config" / "claude-accounts.json"
CLASSES = ("authority", "knowledge")
SOURCES = ("env", "shell", "file")
LAUNCHD_NEEDS = ("env", "file", "codex_home", "aws_profile")
LAUNCHD_REDACTED = ("missing", "wrong-identity", "unclassified", "unreadable")
# launchd starts a job with no login shell. The plist PATH wins when it declares
# one; this is the fallback for a plist that does not.
LAUNCHD_FALLBACK_PATH = "{home}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
# Builtins whose arguments are NAME or NAME=value. `local` is left out on
# purpose: a function-local variable never reaches the environment.
DECLARE_BUILTINS = ("export", "typeset", "declare", "readonly")
SOURCE_BUILTINS = ("source", ".")
SHELL_PUNCTUATION = set("();<>|&")
# Words that open a compound command. Stripped before the command itself is
# read: `if x; then source ~/.y; fi` is the shape the gcloud installer writes,
# and reading only the first word saw `then` and skipped it (PR #345 round 3).
SHELL_KEYWORDS = ("if", "then", "else", "elif", "do", "while", "until", "{", "!")
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# Only for a line shlex cannot tokenize (a quote left open for a multi-line value).
FALLBACK_ASSIGN_RE = re.compile(
    r"^\s*(?:(?:export|typeset|declare|readonly)(?:\s+[-+]\w+)*\s+)?([A-Za-z_][A-Za-z0-9_]*)=")
# Subdirectory levels walked under a scan dir. Bounded because
# ~/.config/kipi/worktrees holds whole repo checkouts full of secret-NAMED
# source files, which is also why a directory holding .git is never entered.
SCAN_DEPTH = 3
# Absent is normal (not every machine has every profile). Anything else that
# stops a read is UNREADABLE: the review of PR #345 caught the old code
# folding a permission error into "absent" and reporting GREEN.
ABSENT = (FileNotFoundError, NotADirectoryError)


class RegistryError(Exception):
    pass


def load_tag_lint():
    """Import decision-origin-tag-lint.py, the owner of the tag vocabulary."""
    path = SCRIPTS / "decision-origin-tag-lint.py"
    spec = importlib.util.spec_from_file_location("decision_origin_tag_lint", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_registry(path):
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RegistryError(f"cannot read registry {path}: {exc}")
    rows = data.get("rows") or []
    # Zero rows would report every discovered name as unclassified or, with
    # discovery off, pass on nothing. Either way the run means nothing.
    if not rows:
        raise RegistryError(f"registry {path} has zero rows")
    for row in rows:
        validate_row(row, data.get("scan_dirs", []))
    return data


def validate_row(row, scan_dirs=()):
    if row.get("class") not in CLASSES:
        raise RegistryError(f"row {row.get('id')!r} has class {row.get('class')!r}, "
                            f"expected one of {CLASSES}")
    if row.get("kind") not in ("env", "file") or not row.get("id"):
        raise RegistryError(f"row {row!r} needs an id and kind env or file")
    if row["kind"] == "file" and "glob" in row:
        glob_prefix(row, scan_dirs)
        return
    path = row.get("path")
    if row["kind"] == "file" and not (isinstance(path, str) and path):
        raise RegistryError(f"file row {row['id']!r} needs a non-empty path")


def glob_prefix(row, scan_dirs):
    """The one directory a glob row classifies, or RegistryError.

    Rounds 2 and 3 of the PR #345 review: an exact-path registry can never
    classify what a Chromium profile or spillover-ratchet.py keeps minting, so
    the file scan could never hold GREEN. A glob row fixes that and is also a
    blanket that could hide a real secret, so its only legal shape is
    `<literal dir>/*`, and that dir may not be a scan dir itself. A new sibling
    directory stays UNCLASSIFIED, which is the point.
    """
    glob = row.get("glob")
    prefix = glob[:-2] if isinstance(glob, str) and glob.endswith("/*") else ""
    if not prefix or any(c in prefix for c in "*?["):
        raise RegistryError(f"file row {row['id']!r}: glob {glob!r} must be "
                            "<literal dir>/* with no other wildcard")
    # Round 5: string equality let `~/.config/*` or `~/*` through, and an
    # ancestor of a scan dir blankets it just as surely. normpath folds `..`.
    norm = posixpath.normpath(prefix)
    for d in scan_dirs:
        d = posixpath.normpath(d)
        if d == norm or d.startswith(norm.rstrip("/") + "/"):
            raise RegistryError(f"file row {row['id']!r}: glob {glob!r} blankets the "
                                f"scan dir {d!r}, which would classify every secret in it")
    return prefix


def expand(home, raw):
    return pathlib.Path(home) / raw[2:] if raw.startswith("~/") else pathlib.Path(raw)


def display(home, path):
    try:
        return "~/" + str(pathlib.Path(path).relative_to(home))
    except ValueError:
        return str(path)


def probe_file(path):
    """Existence, mode and whether THIS process can open it. Reads no bytes."""
    try:
        info = os.stat(path)
    except ABSENT:
        return {"state": "absent"}
    except OSError:
        return {"state": "denied"}
    mode = f"{stat.S_IMODE(info.st_mode):04o}"
    # Opening a FIFO read-only blocks until a writer appears, so the run hung.
    if not stat.S_ISREG(info.st_mode):
        return {"state": "not-regular", "mode": mode}
    try:
        fd = os.open(path, os.O_RDONLY)
        os.close(fd)
        state = "reachable"
    except OSError:
        state = "denied"
    return {"state": state, "mode": mode, "own": info.st_uid == os.getuid()}


def env_names(name_re):
    return sorted(k for k in os.environ if name_re.search(k))


def strip_comment(line):
    """The line up to its first shell comment.

    Round 5: shlex commenters="#" opened a comment at ANY `#`, so `${#arr}` or a
    URL fragment hid every later export on the line and the scan read GREEN. The
    shell opens a comment only at the start of an unquoted word, so track quotes
    and word starts here and hand shlex no commenters at all.
    """
    quote, escaped, word_start = "", False, True
    for i, ch in enumerate(line):
        if escaped:
            escaped, word_start = False, False
        elif quote:
            if ch == quote:
                quote = ""
            elif ch == "\\" and quote == '"':
                escaped = True
        elif ch == "\\":
            escaped, word_start = True, False
        elif ch in "'\"":
            quote, word_start = ch, False
        elif ch == "#" and word_start:
            return line[:i]
        else:
            word_start = ch.isspace() or ch in SHELL_PUNCTUATION
    return line


def shell_commands(line):
    """Split one profile line into commands (lists of words), quotes respected."""
    lexer = shlex.shlex(strip_comment(line), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:
        match = FALLBACK_ASSIGN_RE.match(line)
        return [[match.group(1) + "="]] if match else []
    commands, current = [], []
    for word in words:
        if set(word) <= SHELL_PUNCTUATION:
            commands.append(current)
            current = []
        else:
            current.append(word)
    return [c for c in commands + [current] if c]


def assigned_names(words):
    """Names a command assigns or exports. Values are dropped here, unread."""
    if words[0] in DECLARE_BUILTINS:
        args = [w for w in words[1:] if not w.startswith(("-", "+"))]
        return [n for n in (a.split("=", 1)[0] for a in args) if NAME_RE.match(n)]
    names = []
    for word in words:  # leading NAME=value words, as in `A=1 B=2 cmd`
        name, has_equals, _ = word.partition("=")
        if not has_equals or not NAME_RE.match(name):
            break
        names.append(name)
    return names


def strip_keywords(words):
    while words and words[0] in SHELL_KEYWORDS:
        words = words[1:]
    return words


def sourced_path(arg, home):
    """The literal file `source ARG` reads, or None when ARG is computed."""
    for var in ("${HOME}", "$HOME"):
        if arg.startswith(var + "/"):
            arg = str(home) + arg[len(var):]
    if arg.startswith("~/"):
        arg = str(home) + arg[1:]
    if "$" in arg or "`" in arg:
        return None
    path = pathlib.Path(arg)
    return path if path.is_absolute() else pathlib.Path(home) / path


def read_profile(raw, path, report):
    """Profile text, or None. Absent is silent; unreadable is a problem."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except ABSENT:
        return None
    except OSError as exc:
        report["unreadable"].append(f"{raw}: {type(exc).__name__}")
        return None


def shell_export_names(home, shell_files, name_re, report):
    """Walk the profiles and the literal files they source. Returns (name, where)."""
    found, seen = [], set()
    queue = [(raw, expand(home, raw)) for raw in shell_files]
    while queue:
        raw, path = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        text = read_profile(raw, path, report)
        for line in (text or "").splitlines():
            for words in map(strip_keywords, shell_commands(line)):
                if not words:
                    continue
                if words[0] in SOURCE_BUILTINS and len(words) > 1:
                    target = sourced_path(words[1], home)
                    if target is None:
                        report["not_scanned"].append(f"{words[1]} (sourced from {raw})")
                    else:
                        queue.append((display(home, target), target))
                    continue
                found += [(n, raw) for n in assigned_names(words)
                          if name_re.search(n) and (n, raw) not in found]
    return found


def scanned_files(home, scan_dirs, name_re, report):
    found = []

    def unreadable(exc):
        if not isinstance(exc, ABSENT):
            report["unreadable"].append(f"{display(home, exc.filename)}: {type(exc).__name__}")

    for raw in scan_dirs:
        base = expand(home, raw)
        for dirpath, dirnames, filenames in os.walk(base, onerror=unreadable):
            rel = pathlib.Path(dirpath).relative_to(base)
            dirnames[:] = sorted(d for d in dirnames if len(rel.parts) < SCAN_DEPTH
                                 and not os.path.lexists(os.path.join(dirpath, d, ".git")))
            found += [f"{raw.rstrip('/')}/{(rel / n).as_posix()}" for n in sorted(filenames)
                      if name_re.search(n)]
    return found


def discover(registry, home, sources):
    """Return (lines, unclassified, report) for every source requested."""
    name_re = re.compile(registry.get("secret_name_re", "(?i)(token|key|secret)"))
    by_env = {r["id"]: r for r in registry["rows"] if r["kind"] == "env"}
    by_path = {r["path"]: r for r in registry["rows"] if r["kind"] == "file" and "path" in r}
    globs = [(glob_prefix(r, ()) + "/", r) for r in registry["rows"] if "glob" in r]
    lines, unclassified = [], []
    report = {"unreadable": [], "not_scanned": []}
    if "env" in sources:
        for name in env_names(name_re):
            lines.append(describe(by_env.get(name), name, "env", "present", unclassified))
    if "shell" in sources:
        shell_files = registry.get("shell_files", [])
        for name, raw in shell_export_names(home, shell_files, name_re, report):
            lines.append(describe(by_env.get(name), name, f"assigned in {raw}", "present",
                                  unclassified))
    if "file" in sources:
        scanned = scanned_files(home, registry.get("scan_dirs", []), name_re, report)
        for raw in list(by_path) + [p for p in scanned if p not in by_path]:
            info = probe_file(expand(home, raw))
            state = info["state"] + (f" {info['mode']}" if "mode" in info else "")
            row = by_path.get(raw) or next((r for pre, r in globs if raw.startswith(pre)), None)
            where = "file" if row is None or "path" in row else f"file {raw}"
            lines.append(describe(row, raw, where, state, unclassified))
    return lines, unclassified, report


def describe(row, name, where, state, unclassified):
    if row is None:
        unclassified.append(name)
        return f"[UNCLASSIFIED] {name}  ({where}, {state})  no registry row"
    label = row["class"].upper()
    tail = f"  decision {row['decision']}" if row.get("decision") else ""
    return f"[{label}] {row['id']}  ({where}, {state})  grants: {row.get('grants', '?')}{tail}"


def binding_problem(row, sections, decisions_path, tag_lint):
    """Why this authority row is not bound to a decision, or None if it is."""
    ref = row.get("decision")
    if not ref:
        return f"{row['id']}: authority row has no decision id"
    body = sections.get(ref)
    if body is None:
        return f"{row['id']}: decision {ref} not found in {decisions_path}"
    # The section's first tag is its Origin line. Group 2 of the owner's regex
    # is the CLAUDE-RECOMMENDED outcome; a recommendation the operator rejected
    # is a record of NOT deciding, so it binds nothing.
    tag = tag_lint.VALID_TAG_RE.search(body)
    if tag is None:
        return f"{row['id']}: decision {ref} carries no origin tag"
    if tag.group(2) == "REJECTED":
        return f"{row['id']}: decision {ref} is tagged {tag.group(0)}, which binds nothing"
    if f"`{row['id']}`" not in body:
        return f"{row['id']}: decision {ref} does not name `{row['id']}`"
    return None


def unbound_authority_rows(registry, decisions_path, tag_lint):
    """Every authority row needs a decision section that is tagged and names it."""
    try:
        text = pathlib.Path(decisions_path).read_text(encoding="utf-8")
    except OSError as exc:
        return [f"cannot read decisions file {decisions_path}: {exc}"]
    sections = {heading.split(":")[0].strip(): body
                for _, heading, body in tag_lint.extract_sections(text)}
    problems = [binding_problem(row, sections, decisions_path, tag_lint)
                for row in registry["rows"] if row["class"] == "authority"]
    return [p for p in problems if p]


def instance_checkout_problem(decisions_flag):
    """Why the default decisions file is the wrong one here, or None.

    The script and registry ship to every instance through the synced q-system/
    tree, and an instance's decisions.md never carries the skeleton's
    RULE-2026-09-13 sections, so a run there reported 20 unbound rows that mean
    nothing (PR #345 round 3). Same skeleton test capability-gate.py uses:
    instance-registry.json at the repo root.
    """
    if decisions_flag is not None:
        return None
    registry = QROOT.parent / "instance-registry.json"
    if registry.is_file():
        return None
    return (f"no {registry} here, so this is an instance checkout. The decisions "
            "this binds against live in the kipi-system skeleton: run it there, "
            "or pass --decisions.")


def _read_json(path):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_json_text(text):
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _secret_value(path):
    """A value for a same-process identity comparison. Never returned to output."""
    try:
        return pathlib.Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def _same_path(a, b):
    return os.path.realpath(str(a)) == os.path.realpath(str(b))


def _login_label(home, path):
    if _same_path(path, pathlib.Path(home) / ".claude"):
        return "default"
    name = pathlib.Path(path).name.lstrip(".")
    return name[len("claude-"):] if name.startswith("claude-") else name


def _launchd_env(home, plist_env):
    """HOME and the plist PATH, plus the EnvironmentVariables the plist declares."""
    path = plist_env.get("PATH") or LAUNCHD_FALLBACK_PATH.format(home=home)
    env = {"HOME": str(home), "PATH": path}
    for key in ("USER", "LOGNAME"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    for key, value in plist_env.items():
        if key not in ("HOME", "PATH"):
            env[str(key)] = str(value)
    return env


def _installed_launchd_jobs(home):
    """(label, plist EnvironmentVariables, plist path) for every owned label."""
    base = pathlib.Path(home) / "Library" / "LaunchAgents"
    found = {}
    for pattern in ("com.kipi.*.plist", "com.chief.*.plist"):
        for path in sorted(base.glob(pattern)):
            try:
                data = plistlib.loads(path.read_bytes())
            except (OSError, ValueError, TypeError):
                found[path.stem] = (path.stem, None, path)
                continue
            label = data.get("Label") or path.stem
            env = data.get("EnvironmentVariables") or {}
            found[label] = (label, env if isinstance(env, dict) else {}, path)
    return [found[key] for key in sorted(found)]


def _resolve_launchd_env(need, env, home):
    name = need.get("name") or need.get("id")
    if not name:
        return "missing", "env need has no name"
    value = env.get(name)
    if value:
        founder_raw = need.get("founder_file")
        if need.get("identity") == "sana" and founder_raw:
            founder = _secret_value(expand(home, founder_raw))
            if founder is not None and value == founder:
                return "wrong-identity", f"env {name} is the founder key"
        return "ok", f"env {name} set"
    if need.get("identity") != "sana":
        return "missing", f"env {name} empty"
    sana_raw = need.get("sana_file")
    founder_raw = need.get("founder_file")
    sana_path = expand(home, sana_raw) if sana_raw else None
    sana_state = probe_file(sana_path)["state"] if sana_path else "absent"
    if sana_state == "reachable" and _secret_value(sana_path):
        return "ok", f"env {name} empty; linear-identity-env.sh sources {sana_raw}"
    if sana_state == "reachable":
        sana_reason = f"{sana_raw} is empty"
    elif sana_raw:
        sana_reason = f"{sana_raw} absent"
    else:
        sana_reason = ""
    if founder_raw and probe_file(expand(home, founder_raw))["state"] == "reachable":
        detail = f"env {name} empty"
        if sana_reason:
            detail += f"; {sana_reason}"
        return "wrong-identity", f"{detail}; resolves to {founder_raw} (founder)"
    if sana_raw:
        return "missing", f"env {name} empty; {sana_reason}"
    return "missing", f"env {name} empty"


def _resolve_launchd_file(need, home):
    raw = need.get("path")
    if not raw:
        return "missing", "file need has no path"
    info = probe_file(expand(home, raw))
    if info["state"] == "reachable":
        return "ok", f"file {raw} reachable"
    if info["state"] == "absent":
        return "missing", f"file {raw} absent"
    return "missing", f"file {raw} {info['state']}"


def _codex_account(home, raw):
    """(state, account id, auth path). The account id never reaches output."""
    auth = expand(home, raw) / "auth.json"
    info = probe_file(auth)
    if info["state"] != "reachable":
        return info["state"], None, auth
    data = _read_json(auth)
    if not isinstance(data, dict):
        return "unreadable", None, auth
    tokens = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
    account = (data.get("account_id") or data.get("accountId")
               or tokens.get("account_id") or tokens.get("accountId"))
    if not account:
        return "no-account-id", None, auth
    return "ok", str(account), auth


def _resolve_aws_profile(need, env):
    profile = need.get("profile")
    model = need.get("model") or "anthropic.claude-opus-5"
    region = need.get("region") or "us-east-1"
    aws = shutil.which("aws", path=env.get("PATH"))
    if not aws:
        return "missing", f"aws CLI not on PATH for profile {profile}"
    cmd = [aws, "bedrock", "get-foundation-model-availability", "--model-id",
           model, "--profile", str(profile), "--region", region, "--output", "json"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=45)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "missing", f"profile {profile}: {type(exc).__name__}"
    if proc.returncode != 0:
        low = (proc.stdout + " " + proc.stderr).lower()
        if any(word in low for word in ("credential", "profile", "token", "sso",
                                        "unable to locate", "could not connect",
                                        "timed out", "timeout")):
            return "missing", f"profile {profile}: credentials unavailable"
        return "wrong-identity", (
            f"profile {profile}: Bedrock model {model} refused (use-case form)")
    data = _read_json_text(proc.stdout)
    agreement = ((data or {}).get("agreementAvailability") or {}).get("status")
    if agreement == "AVAILABLE":
        return "ok", f"profile {profile}: Bedrock model {model} available"
    return "wrong-identity", (
        f"profile {profile}: Bedrock model {model} refused (use-case form: "
        f"{agreement or 'unknown'})")


def _accounts_file(registry, override):
    cfg = registry.get("logins") if isinstance(registry.get("logins"), dict) else {}
    raw = override or cfg.get("accounts_file") or str(DEFAULT_CLAUDE_ACCOUNTS)
    path = pathlib.Path(raw)
    if path.is_absolute():
        return path
    repo_root = SCRIPTS.parents[2]
    candidate = repo_root / path
    if candidate.exists() or not (QROOT / path).exists():
        return candidate
    return QROOT / path


def _login_specs(registry, home, accounts_override):
    """One row per declared claude-accounts.json login, plus the explicit
    spelling of ~/.claude as an informational finding. The fleet never uses
    that spelling (claude_failover.env_for unsets it for the default login),
    so it must not turn the credential check red."""
    cfg = registry.get("logins")
    if not cfg:
        return [], None
    path = _accounts_file(registry, accounts_override)
    data = _read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("accounts"), list):
        return [], path
    specs, seen_default = [], False
    for raw in data.get("accounts") or []:
        if not isinstance(raw, str) or not raw.strip():
            continue
        account = expand(home, raw)
        label = _login_label(home, account)
        if label == "default":
            if not seen_default:
                specs.append({"name": "default", "config_dir": raw,
                              "spelling": "unset"})
                specs.append({"name": "default-explicit", "config_dir": raw,
                              "spelling": "explicit", "informational": True})
                seen_default = True
        else:
            specs.append({"name": label, "config_dir": raw, "spelling": "explicit"})
    if not seen_default:
        specs.insert(0, {"name": "default-explicit", "config_dir": "~/.claude",
                         "spelling": "explicit", "informational": True})
        specs.insert(0, {"name": "default", "config_dir": "~/.claude",
                         "spelling": "unset"})
    return specs, path


def _failover_outcomes(home):
    """Last claude-failover.jsonl row per account label. A usage limit stays a
    `limit`, never a logged-out verdict: the log records account exhaustion."""
    path = pathlib.Path(home) / ".config" / "kipi" / "claude-failover.jsonl"
    last = {}
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                row = _read_json_text(line)
                if isinstance(row, dict) and row.get("account"):
                    labels = {str(row["account"])}
                    out = row.get("out")
                    if isinstance(out, list):
                        labels.update(str(account) for account in out)
                    for account in labels:
                        last[account] = row
    except OSError:
        return {}
    outcomes = {}
    for account, row in last.items():
        if account in (row.get("out") or []):
            outcomes[account] = "limit"
        elif row.get("rc") == 0:
            outcomes[account] = "ok"
        else:
            outcomes[account] = f"exit {row.get('rc')}"
    return outcomes


def _resolve_login(spec, home, now, failovers):
    label = spec["name"]
    account = expand(home, spec["config_dir"])
    if not account.is_dir():
        return "missing", f"{label}: login dir {display(home, account)} absent"
    env = {"HOME": str(home),
           "PATH": LAUNCHD_FALLBACK_PATH.format(home=home)}
    for key in ("USER", "LOGNAME"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    if spec.get("spelling") == "explicit":
        env["CLAUDE_CONFIG_DIR"] = str(account)
    claude = shutil.which("claude", path=env["PATH"])
    if not claude:
        return "missing", f"{label}: claude CLI not on PATH"
    try:
        proc = subprocess.run([claude, "auth", "status", "--json"], env=env,
                              capture_output=True, text=True, timeout=30,
                              cwd=str(home))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "missing", f"{label}: auth status {type(exc).__name__}"
    data = _read_json_text(proc.stdout)
    if not isinstance(data, dict):
        return "missing", f"{label}: auth status unreadable"
    logged_in = data.get("loggedIn") is True
    email = data.get("email") if isinstance(data.get("email"), str) else ""
    domain = email.rsplit("@", 1)[1] if "@" in email else "unknown"
    failover = failovers.get(_login_label(home, account), "none")
    tail = f"; last-failover {failover}"
    state = f"loggedIn={'true' if logged_in else 'false'}, {domain}"
    status = "ok"
    expires = data.get("loginExpiresAt")
    if isinstance(expires, str) and expires:
        try:
            when = datetime.datetime.fromisoformat(expires.replace("Z", "+00:00"))
        except ValueError:
            return "missing", f"{label}: loginExpiresAt unreadable{tail}"
        if when.tzinfo is None:
            when = when.replace(tzinfo=datetime.timezone.utc)
        seconds = (when - now).total_seconds()
        if seconds < 0:
            status, state = "missing", state + ", login expired"
        else:
            days = int(seconds // 86400)
            state += f", expires in {days}d"
            if seconds < 7 * 86400:
                status = "missing"
    else:
        state += ", no loginExpiresAt"
    if not logged_in:
        status, state = "missing", state + ", logged out"
    return status, f"{label} ({display(home, account)}): {state}{tail}"


def _consumer_in_text(path, needle):
    try:
        if pathlib.Path(path).stat().st_size > 2_000_000:
            return False
        return needle in pathlib.Path(path).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False


def _repo_mentions(needle):
    skip = {".git", "worktrees", "node_modules", "__pycache__", ".venv", "venv",
            "dist", "build", "test", "tests", "__tests__"}
    suffixes = {".py", ".sh", ".json", ".jsonl", ".plist", ".md", ".yaml", ".yml",
                ".toml", ".txt", ".zsh", ".command"}
    root = SCRIPTS.parents[2]
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip]
        for name in filenames:
            if name.startswith(("test_", "test-")):
                continue
            if pathlib.Path(name).suffix in suffixes:
                if _consumer_in_text(pathlib.Path(dirpath) / name, needle):
                    return True
    return False


def _orphan_claude_logins(home, specs):
    """A ~/.claude-* login dir nothing in code, a plist or crontab consumes."""
    consumers = set()
    for spec in specs:
        consumers.add(os.path.realpath(str(expand(home, spec["config_dir"]))))
    orphans = []
    for path in sorted(pathlib.Path(home).glob(".claude-*")):
        if not path.is_dir() or path.name.startswith(".claude-empty-"):
            continue
        if os.path.realpath(str(path)) in consumers:
            continue
        if not any((path / marker).exists() for marker in
                   (".claude.json", ".credentials.json", "settings.json")):
            continue
        name = path.name
        found = _repo_mentions(name)
        if not found:
            for plist in (pathlib.Path(home) / "Library" / "LaunchAgents").glob("*.plist"):
                if _consumer_in_text(plist, name):
                    found = True
                    break
        if not found:
            for cfg in (".claude/settings.json", ".claude/settings.local.json"):
                if _consumer_in_text(pathlib.Path(home) / cfg, name):
                    found = True
                    break
        if not found:
            try:
                cron = subprocess.run(["crontab", "-l"], capture_output=True,
                                      text=True, timeout=10)
                found = name in (cron.stdout or "")
            except (OSError, subprocess.TimeoutExpired):
                found = False
        if not found:
            orphans.append(path)
    return orphans


def load_launchd_registry(path):
    data = _read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise RegistryError(f"launchd registry {path} needs a jobs list")
    for row in data["jobs"]:
        if not isinstance(row, dict) or not isinstance(row.get("label"), str):
            raise RegistryError(f"launchd registry {path} has a row with no label")
        needs = row.get("needs") or []
        if not isinstance(needs, list):
            raise RegistryError(f"launchd row {row.get('label')!r} needs a list")
        for need in needs:
            if not isinstance(need, dict) or need.get("kind") not in LAUNCHD_NEEDS:
                raise RegistryError(
                    f"launchd row {row.get('label')!r} has a need outside {LAUNCHD_NEEDS}")
    return data


def _launchd_key(label, kind, name):
    return f"{label}:{kind}:{name}"


def launchd_report(registry_path, home, now=None, accounts_override=None):
    registry = load_launchd_registry(registry_path)
    now = now or datetime.datetime.now(datetime.timezone.utc)
    by_label = {row["label"]: row for row in registry["jobs"]}
    lines, red = [], []

    def add(status, key, detail):
        lines.append(f"[{status.upper()}] {key}  {detail}")
        if status in LAUNCHD_REDACTED:
            red.append(key)

    for label, plist_env, path in _installed_launchd_jobs(home):
        row = by_label.get(label)
        if row is None:
            add("unclassified", f"job:{label}",
                "no launchd-needs.json row; declare what this job needs")
            continue
        if plist_env is None:
            add("unreadable", f"job:{label}", "plist cannot be parsed")
            continue
        env = _launchd_env(home, plist_env)
        needs = row.get("needs") or []
        if not needs:
            lines.append(f"[OK] job:{label}  no declared credential needs")
        codex = []
        for need in needs:
            kind = need.get("kind")
            if kind == "env":
                status, detail = _resolve_launchd_env(need, env, home)
                add(status, _launchd_key(label, "env", need.get("name") or "?"), detail)
            elif kind == "file":
                status, detail = _resolve_launchd_file(need, home)
                raw = need.get("path") or "?"
                add(status, _launchd_key(label, "file", raw), detail)
            elif kind == "aws_profile":
                status, detail = _resolve_aws_profile(need, env)
                add(status, _launchd_key(label, "bedrock", need.get("profile") or "?"),
                    detail)
            elif kind == "codex_home":
                codex.append(need)
        accounts = {}
        for need in codex:
            raw = need.get("path") or "?"
            state, account, auth = _codex_account(home, raw)
            key = _launchd_key(label, "codex", raw)
            if state != "ok":
                add("missing", key, f"codex home {raw}: auth.json {state}")
            else:
                accounts.setdefault((need.get("account_group") or "codex", account),
                                    []).append((key, raw))
        for entries in accounts.values():
            if len(entries) > 1:
                names = ", ".join(raw for _, raw in entries)
                for key, raw in entries:
                    add("wrong-identity", key,
                        f"codex home {raw}: duplicate codex account with {names}")
            else:
                key, raw = entries[0]
                add("ok", key, f"codex home {raw} resolves one account")

    specs, accounts_path = _login_specs(registry, home, accounts_override)
    if registry.get("logins") and accounts_path is not None and not specs:
        add("missing", "login:claude-accounts",
            f"cannot read claude-accounts.json at {accounts_path}")
    failovers = _failover_outcomes(home)
    for spec in specs:
        status, detail = _resolve_login(spec, home, now, failovers)
        if spec.get("informational"):
            status = "finding"
            detail += "; no fleet consumer uses this spelling"
        add(status, f"login:{spec['name']}", detail)
    if isinstance(registry.get("logins"), dict) and registry["logins"].get("orphan_scan"):
        for path in _orphan_claude_logins(home, specs):
            add("missing", f"login:orphan:{path.name}",
                f"{display(home, path)} has no consumer")

    verdict = "RED" if red else "GREEN"
    lines.append(f"{verdict}: {len(red)} launchd need(s) red")
    return lines, red


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--registry", default=None)
    ap.add_argument("--decisions", default=None,
                    help="decisions.md to bind against (default: the skeleton's own)")
    ap.add_argument("--home", default=str(pathlib.Path.home()))
    ap.add_argument("--source", action="append", choices=SOURCES,
                    help="limit discovery to one source; repeatable (default: all)")
    ap.add_argument("--launchd", action="store_true",
                    help="resolve the launchd job credential registry (ASK-7564)")
    ap.add_argument("--launchd-registry", default=None,
                    help="launchd-needs.json (default: the skeleton's own)")
    ap.add_argument("--claude-accounts", default=None,
                    help="claude-accounts.json for --launchd login rows")
    args = ap.parse_args(argv)
    if args.launchd:
        registry_path = args.launchd_registry or args.registry or str(DEFAULT_LAUNCHD_REGISTRY)
        try:
            lines, red = launchd_report(registry_path, args.home,
                                        accounts_override=args.claude_accounts)
        except RegistryError as exc:
            print(f"secret-reach-inventory: {exc}", file=sys.stderr)
            return 2
        for line in lines:
            print(f"  {line}")
        return 1 if red else 0
    problem = instance_checkout_problem(args.decisions)
    if problem:
        print(f"secret-reach-inventory: {problem}", file=sys.stderr)
        return 2
    try:
        registry = load_registry(args.registry or str(DEFAULT_REGISTRY))
    except RegistryError as exc:
        print(f"secret-reach-inventory: {exc}", file=sys.stderr)
        return 2
    sources = tuple(args.source or SOURCES)
    lines, unclassified, report = discover(registry, args.home, sources)
    decisions = args.decisions or str(DEFAULT_DECISIONS)
    problems = unbound_authority_rows(registry, decisions, load_tag_lint())
    print(f"secret-reach-inventory: uid {os.getuid()}, sources {', '.join(sources)}")
    for line in lines:
        print(f"  {line}")
    for item in report["unreadable"]:
        print(f"  [UNREADABLE] {item}")
    for item in report["not_scanned"]:
        print(f"  [NOT-SCANNED] {item}  computed path, not followed")
    for problem in problems:
        print(f"  [UNBOUND] {problem}")
    verdict = "RED" if unclassified or problems or report["unreadable"] else "GREEN"
    print(f"{verdict}: {len(lines)} reachable-surface rows, "
          f"{len(unclassified)} unclassified, {len(report['unreadable'])} unreadable, "
          f"{len(problems)} unbound authority rows, "
          f"{len(report['not_scanned'])} sourced paths not scanned")
    return 1 if verdict == "RED" else 0


if __name__ == "__main__":
    sys.exit(main())