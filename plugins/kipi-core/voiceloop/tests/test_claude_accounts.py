"""One account-move rule for every plan-billed claude call (ASK-7551).

The three refusal texts are the CLI's, measured 2026-12-20. The shared module
is the one place that decides a failed run belongs to another login; the
q-system claude_failover and (later) chief both read it.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from voiceloop import claude_accounts as ca  # noqa: E402

WEEKLY = "You've hit your weekly limit · resets Dec 1 at 1pm (America/Los_Angeles)"
SIGNED_OUT = "OAuth session expired and could not be refreshed"
OTHER_SIGN_IN = ("To continue on the current sign-in, add --allow-account-switch "
                 "(same session) or --fork-session (a copy)")


def _seen(text, *, rc=1, stream="stdout", **extra):
    seen = {"stdout": "", "stderr": "", "returncode": rc}
    seen[stream] = text
    seen.update(extra)
    return seen


def test_the_three_measured_refusals_each_have_a_move_reason():
    assert ca.should_move(_seen(WEEKLY)) is not None
    assert ca.should_move(_seen(SIGNED_OUT, stream="stderr")) is not None
    assert ca.should_move(_seen(OTHER_SIGN_IN, stream="stderr")) is not None
    # The third one names the account switch; it must not read as a usage limit.
    assert ca.should_move(_seen(OTHER_SIGN_IN, stream="stderr")) == \
        "session was made on another sign-in"


def test_a_5xx_and_a_timeout_have_no_move_reason():
    assert ca.should_move(_seen("API Error: 529 Overloaded. This is a server-side issue",
                                 stream="stderr")) is None
    assert ca.should_move(_seen("HTTP 500", api_error_status=500)) is None
    assert ca.should_move(subprocess.TimeoutExpired(["claude"], 1)) is None
    assert ca.should_move({"timed_out": True, "stderr": WEEKLY}) is None


def test_an_exit_zero_move_needs_the_clis_own_limit_notice_only():
    assert ca.should_move(_seen(WEEKLY + "\n", rc=0)) is not None
    assert ca.should_move(_seen("Done. The client retries on a rate limit.", rc=0)) is None
    assert ca.should_move(_seen("We discuss the rate limit here.\nAnd more.", rc=0)) is None


def test_normalize_env_removes_every_spelling_of_the_interactive_login(tmp_path, monkeypatch):
    home = tmp_path / "home"
    default = home / ".claude"
    bots = home / ".claude-bots"
    default.mkdir(parents=True)
    bots.mkdir()
    link = tmp_path / "linked-claude"
    link.symlink_to(default, target_is_directory=True)
    monkeypatch.setenv("KIPI_DEFAULT_CONFIG_DIR", str(default))
    for spelling in (str(default), str(default) + "/", "~/.claude", str(link)):
        env = {"HOME": str(home), "CLAUDE_CONFIG_DIR": spelling, "PATH": "/bin"}
        assert "CLAUDE_CONFIG_DIR" not in ca.normalize_env(env), spelling
    kept = {"HOME": str(home), "CLAUDE_CONFIG_DIR": str(bots)}
    assert ca.normalize_env(kept)["CLAUDE_CONFIG_DIR"] == str(bots)


def test_same_account_compares_the_claude_ai_account_not_the_dir(tmp_path, monkeypatch):
    home = tmp_path / "home"
    default = home / ".claude"
    bots = home / ".claude-bots"
    routines = home / ".claude-routines"
    for d in (default, bots, routines):
        d.mkdir(parents=True)
    monkeypatch.setenv("KIPI_DEFAULT_CONFIG_DIR", str(default))
    gmail = {"accountUuid": "u-gmail", "emailAddress": "person@example.com",
             "organizationUuid": "org-gmail"}
    other = {"accountUuid": "u-other", "emailAddress": "other@example.com",
             "organizationUuid": "org-other"}
    (home / ".claude.json").write_text(json.dumps({"oauthAccount": gmail}))
    (bots / ".claude.json").write_text(json.dumps({"oauthAccount": other}))
    (routines / ".claude.json").write_text(json.dumps({"oauthAccount": gmail}))

    his = {"HOME": str(home)}
    on_routines = {"HOME": str(home), "CLAUDE_CONFIG_DIR": str(routines)}
    on_bots = {"HOME": str(home), "CLAUDE_CONFIG_DIR": str(bots)}
    assert ca.same_account(his, on_routines) is True
    assert ca.same_account(his, on_bots) is False
    assert ca.same_account(his, {"HOME": str(home), "CLAUDE_CONFIG_DIR": "~/.claude"}) is True


def test_same_account_reads_two_claude_json_account_documents():
    gmail = {"oauthAccount": {"accountUuid": "u-gmail",
                              "emailAddress": "person@example.com",
                              "organizationUuid": "org-gmail"}}
    other = {"oauthAccount": {"accountUuid": "u-other",
                              "emailAddress": "other@example.com",
                              "organizationUuid": "org-other"}}
    assert ca.same_account(gmail, other) is False
    assert ca.same_account(gmail, {"oauthAccount": dict(gmail["oauthAccount"])}) is True


def test_accounts_keep_the_listed_order_and_skip_dirs_that_do_not_exist(tmp_path, monkeypatch):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    listing = tmp_path / "claude-accounts.json"
    listing.write_text(json.dumps({"accounts": [str(first), str(tmp_path / "gone"),
                                                str(second)]}))
    assert ca.accounts(listing) == [str(first), str(second)]
    monkeypatch.setenv("KIPI_CLAUDE_ACCOUNTS", str(listing))
    assert ca.accounts() == [str(first), str(second)]