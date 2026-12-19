#!/usr/bin/env python3
"""A paused dispatcher checkout is the no-dispatch repo, not a stuck PR (ASK-7374).

The dispatcher runs the skeleton from its pinned checkout
(~/.local/state/kipi/dispatch/kipi-system), while the registry names the shared
checkout (~/projects/kipi-system). stall-sweep checked only the registry path, so a
pacer pause on the pinned checkout left every home-repo PR in the stuck-PR
population and review-redrive.py selecting a PR that its only consumer was
intentionally not running.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sweep = _load("stall_sweep_dispatch_pause_under_test", SCRIPTS / "stall-sweep.py")
SLUG = "assafkip/kipi-system"


def _checkout(tmp_path, monkeypatch, paused: bool):
    home = tmp_path / "home"
    pinned = home / ".local" / "state" / "kipi" / "dispatch" / "kipi-system"
    pinned.mkdir(parents=True)
    (pinned / ".git").write_text("gitdir: /tmp/kipi-system-gitdir\n")
    if paused:
        (pinned / ".kipi-no-dispatch").write_text("PACER usage pause: weekly cap\n")
    shared = tmp_path / "shared"
    shared.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(sweep, "owner_repos", lambda *a, **k: [])
    return shared


def test_a_paused_pinned_dispatch_checkout_excludes_the_repo(tmp_path, monkeypatch):
    shared = _checkout(tmp_path, monkeypatch, paused=True)
    extra, excluded = sweep.outside_repos([SLUG], {SLUG: str(shared)}, [])
    assert extra == {}
    assert SLUG in excluded
    assert "dispatch checkout" in excluded[SLUG]
    assert ".kipi-no-dispatch" in excluded[SLUG]


def test_an_unpaused_pinned_dispatch_checkout_stays_in_the_population(tmp_path, monkeypatch):
    shared = _checkout(tmp_path, monkeypatch, paused=False)
    extra, excluded = sweep.outside_repos([SLUG], {SLUG: str(shared)}, [])
    assert extra == {}
    assert excluded == {}