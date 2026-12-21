"""The one account-move rule for a plan-billed `claude` run (ASK-7551).

A run moves to another login only when the failure belongs to the login it ran
on: its usage, its signed-out or expired login, or a session that was made on
another sign-in. A timeout, a spawn error, a 5xx/overloaded and a 400 never move.

The order is `claude-accounts.json` ({"accounts": [...]}, KIPI_CLAUDE_ACCOUNTS for
another file). A dir that does not exist is skipped. An account is a claude.ai
identity, not a directory: two config dirs logged into one account are one
account, so same_account compares the identity read from the CLI's own
`.claude.json`, never the path.

Pure file reads and regexes. No network, no model call, no subprocess.
"""
from __future__ import annotations

import json
import os
import re

#: A listed dir that is not on this machine is not an account.
ACCOUNTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "..", "..", "q-system", ".q-system", "config",
                             "claude-accounts.json")

#: Statuses the CLI sets only for this account's usage or login.
ACCOUNT_STATUSES = frozenset({401, 403, 429})
HEAD = 300
NOTICE_MAX = 400

#: The CLI's own words for this account being out. Same patterns as the
#: failover module always had, plus the session-on-another-sign-in refusal.
USAGE_TEXT = re.compile(r"weekly limit|session limit|usage limit|rate limit", re.I)
LOGIN_TEXT = re.compile(
    r"please run /login|not logged in|invalid api key|authentication_error"
    r"|failed to authenticate|oauth session expired", re.I)
ACCOUNT_SWITCH_TEXT = re.compile(
    r"allow-account-switch|current sign-in"
    r"|session (?:was made|belongs) (?:on |to )?another sign-in", re.I)
#: The one-regex view of the patterns above, kept for callers that import it.
ACCOUNT_TEXT = re.compile(USAGE_TEXT.pattern + "|" + LOGIN_TEXT.pattern
                          + "|" + ACCOUNT_SWITCH_TEXT.pattern, re.I)

#: The exit-0 addition: every line is the CLI's own notice, anchored from its
#: first word. Unanchored, "Done. The client retries on a rate limit." read as
#: a limit.
NOTICE_LINE = re.compile(
    r"^\s{0,3}((you've |you have )?hit your (weekly|usage|session|\d{1,3}-hour) limit"
    r"|(claude ai )?usage limit reached)\b.{0,160}$", re.I)

REASON_USAGE = "usage limit"
REASON_LOGIN = "login"
REASON_ACCOUNT_SWITCH = "session was made on another sign-in"


def _expand(value, env=None):
    """`value` with ~ resolved against env's HOME when it has one."""
    value = os.fspath(value)
    home = (env or {}).get("HOME")
    if home and (value == "~" or value.startswith("~/")):
        value = home + value[1:]
    return os.path.expanduser(value)


def _same_path(a, b):
    """Two spellings of one path, including a symlink and a trailing slash."""
    if os.path.realpath(a) == os.path.realpath(b):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def default_dir(env=None):
    """The interactive login's config dir (KIPI_DEFAULT_CONFIG_DIR is the seam)."""
    src = os.environ if env is None else env
    raw = src.get("KIPI_DEFAULT_CONFIG_DIR")
    if raw is None and env is not None:
        raw = os.environ.get("KIPI_DEFAULT_CONFIG_DIR")
    return _expand(raw or "~/.claude", src)


def normalize_env(env):
    """`env` with a CLAUDE_CONFIG_DIR spelling of the interactive login removed.

    The CLI keys the Keychain item on whether the variable is SET, not on the
    directory: unset reads the login, CLAUDE_CONFIG_DIR=~/.claude reads a
    different one (measured 2026-12-20). The unset spelling is the login, so a
    trailing slash, a ~, or a symlink to it all normalize to no variable.
    """
    out = dict(os.environ if env is None else env)
    if "CLAUDE_CONFIG_DIR" not in out:
        return out
    cfg = out["CLAUDE_CONFIG_DIR"]
    if cfg is None:
        return out
    if _same_path(_expand(cfg, out), default_dir(out)):
        out.pop("CLAUDE_CONFIG_DIR", None)
    return out


def accounts(path=None, default=None):
    """The listed CLAUDE_CONFIG_DIRs that exist, in order.

    `path` wins, then KIPI_CLAUDE_ACCOUNTS, then `default`, then this module's
    config/claude-accounts.json. An unreadable file is no list.
    """
    target = path or os.environ.get("KIPI_CLAUDE_ACCOUNTS") or default or ACCOUNTS_PATH
    try:
        with open(target, encoding="utf-8") as fh:
            listed = json.load(fh).get("accounts") or []
    except (OSError, ValueError, AttributeError):
        return []
    dirs = [os.path.expanduser(str(a)) for a in listed if str(a).strip()]
    return [d for d in dirs if os.path.isdir(d)]


def _account_fields(doc):
    """{uuid, email, org} from a `.claude.json` or a `claude auth status` doc."""
    if not isinstance(doc, dict):
        return {}
    acct = doc.get("oauthAccount")
    if not isinstance(acct, dict):
        acct = doc.get("account") if isinstance(doc.get("account"), dict) else doc
    uuid = acct.get("accountUuid") or acct.get("account_uuid")
    email = acct.get("emailAddress") or acct.get("email")
    org = (acct.get("organizationUuid") or acct.get("orgId")
           or acct.get("organization_id"))
    return {
        "uuid": str(uuid).lower() if uuid else None,
        "email": str(email).strip().lower() if email else None,
        "org": str(org).lower() if org else None,
    }


def _identity_for_dir(config_dir, env=None):
    """The claude.ai account `config_dir` is logged in as, or {} when unread.

    The interactive login is spelled with CLAUDE_CONFIG_DIR unset, and its
    account lives in ~/.claude.json. A named config dir keeps it in its own
    .claude.json. Reading the dir's file directly means no subprocess and no
    second login read.
    """
    config_dir = _expand(config_dir, env)
    if _same_path(config_dir, default_dir(env)):
        path = os.path.join(os.path.dirname(os.path.normpath(default_dir(env))),
                            ".claude.json")
    else:
        path = os.path.join(config_dir, ".claude.json")
    try:
        with open(path, encoding="utf-8") as fh:
            fields = _account_fields(json.load(fh))
    except (OSError, ValueError, AttributeError):
        fields = {}
    return {**fields, "dir": config_dir}


def _identity(value, env=None):
    if isinstance(value, dict) and not any(
            k in value for k in ("CLAUDE_CONFIG_DIR", "HOME", "PATH")):
        if (any(k in value for k in ("loggedIn", "accountUuid", "emailAddress",
                                     "email", "orgId"))
                or isinstance(value.get("oauthAccount"), dict)
                or isinstance(value.get("account"), dict)):
            return {**_account_fields(value), "dir": None}
    if isinstance(value, dict):
        norm = normalize_env(value)
        cfg = norm.get("CLAUDE_CONFIG_DIR")
        return _identity_for_dir(cfg if cfg is not None else default_dir(norm), norm)
    if value is None:
        return _identity_for_dir(default_dir(env), env)
    return _identity_for_dir(value, env)


def same_account(a, b):
    """True when `a` and `b` are the same claude.ai account, not just one dir.

    Each side is a config dir, an env mapping, or a `claude auth status` /
    `.claude.json` account document. Unknown identities fall back to the
    normalized directory, so a machine without a readable .claude.json keeps
    the old path comparison.
    """
    left, right = _identity(a), _identity(b)
    if left.get("uuid") and right.get("uuid"):
        return left["uuid"] == right["uuid"]
    if left.get("email") and right.get("email"):
        if left["email"] != right["email"]:
            return False
        if left.get("org") and right.get("org"):
            return left["org"] == right["org"]
        return True
    if left.get("org") and right.get("org"):
        return left["org"] == right["org"]
    if left.get("dir") and right.get("dir"):
        return _same_path(left["dir"], right["dir"])
    return False


def _text(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value or ""


def _field(seen, name, default=None):
    if isinstance(seen, dict):
        return seen.get(name, default)
    return getattr(seen, name, default)


def should_move(seen):
    """The reason a finished run should move login, or None when it should not.

    `seen` is a subprocess.CompletedProcess, an env/result mapping, or the
    (failed, status, text, whole) shape claude_failover's `said()` already
    computes. Reasons: "usage limit", "login", and "session was made on
    another sign-in".
    """
    if isinstance(seen, BaseException):
        return None
    if isinstance(seen, bytes):
        seen = seen.decode("utf-8", "replace")
    if isinstance(seen, str):
        seen = {"stdout": seen, "stderr": "", "returncode": 1}
    if isinstance(seen, dict) and (seen.get("timed_out") is True
                                   or seen.get("timeout") is True):
        return None
    if isinstance(seen, (tuple, list)) and len(seen) == 4:
        failed, status, text, whole = seen
        return should_move({"failed": failed, "api_error_status": status,
                            "text": text, "whole": whole})
    if isinstance(seen, dict) and {"failed", "text", "whole"} <= set(seen):
        failed = bool(seen.get("failed"))
        status = seen.get("api_error_status")
        text, whole = str(seen.get("text") or ""), str(seen.get("whole") or "")
    else:
        out = _text(_field(seen, "stdout", _field(seen, "out", "")))
        err = _text(_field(seen, "stderr", _field(seen, "err", "")))
        rc = _field(seen, "returncode", _field(seen, "rc", None))
        payload = None
        if isinstance(seen, dict) and "stdout" not in seen and (
                "result" in seen or "is_error" in seen or seen.get("type") == "result"):
            payload = seen
        else:
            try:
                parsed = json.loads(out)
            except (ValueError, TypeError):
                parsed = None
            if isinstance(parsed, dict):
                payload = parsed
        is_error = payload.get("is_error") if payload is not None else _field(seen, "is_error")
        if rc is None:
            failed = bool(is_error) if is_error is not None else True
        else:
            failed = rc != 0
        status = _field(seen, "api_error_status", _field(seen, "status"))
        if payload is not None:
            status = payload.get("api_error_status", status)
        if isinstance(status, int) and status in ACCOUNT_STATUSES:
            failed = True
        failed = failed or bool(is_error) or bool(_field(seen, "failed", False))
        if payload is not None:
            head = str(payload.get("result") or "")[:HEAD]
            whole = (head + "\n" + err).strip()
        else:
            head = out[:HEAD]
            whole = (out + "\n" + err).strip()
        text = head + " " + err[-HEAD:]
    if failed:
        if isinstance(status, int) and status in ACCOUNT_STATUSES:
            return REASON_LOGIN if status in (401, 403) else REASON_USAGE
        if USAGE_TEXT.search(text):
            return REASON_USAGE
        if LOGIN_TEXT.search(text):
            return REASON_LOGIN
        if ACCOUNT_SWITCH_TEXT.search(text):
            return REASON_ACCOUNT_SWITCH
        return None
    lines = [ln for ln in whole.splitlines() if ln.strip()]
    if lines and len(whole) <= NOTICE_MAX and all(NOTICE_LINE.match(ln) for ln in lines):
        return REASON_USAGE
    return None
