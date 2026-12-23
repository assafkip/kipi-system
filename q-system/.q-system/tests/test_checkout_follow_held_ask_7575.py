"""ASK-7575: a checkout that stays held keeps saying so, on the ticket it already opened.

It paged once per state. linear-alert-triage.py closes a held alert nothing counted for 24h as
a condition that stopped, so consulting's week-long hold was closed as recovered.
"""
import importlib.util
import json
import re
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture
def cf(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("cf_7575", SCRIPTS / "checkout-follow.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    pages = tmp_path / "pages"
    stub = tmp_path / "notify.sh"
    stub.write_text(f'#!/bin/bash\nprintf "%s|%s\\n" "$1" "$2" >> "{pages}"\n')
    monkeypatch.setattr(mod, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(mod, "NOTIFY", str(stub))
    mod.pages = lambda: pages.read_text().splitlines() if pages.exists() else []
    clock = [1_000_000.0]
    monkeypatch.setattr(mod.time, "time", lambda: clock[0])
    mod.forward = lambda hours: clock.__setitem__(0, clock[0] + hours * 3600)
    return mod


T = {"name": "live", "path": "/x"}


def test_a_held_checkout_repeats_its_first_page_before_the_quiet_rule_can_close_it(cf):
    cf.outcome(T, "conflict", "2 path(s): a, b")
    cf.forward(1)
    cf.outcome(T, "conflict", "3 path(s): a, b, c")
    assert len(cf.pages()) == 1, "a repeat inside the window is noise"
    cf.forward(20)
    cf.outcome(T, "conflict", "3 path(s): a, b, c")
    first, again = cf.pages()
    assert again == first, "other words open a second ticket instead of counting on the first"
    cf.forward(1)
    cf.outcome(T, "conflict", "3 path(s): a, b, c")
    assert len(cf.pages()) == 2


def test_the_repeat_comes_sooner_than_the_quiet_rule(cf):
    src = (SCRIPTS / "linear-alert-triage.py").read_text()
    quiet = int(re.search(r"^QUIET_HOURS = (\d+)$", src, re.M).group(1))
    assert cf.RESAY_S <= (quiet - 1) * 3600


def test_a_state_paged_before_this_change_is_said_again_once(cf):
    cf.STATE_DIR.mkdir()
    cf._state_file("live").write_text(json.dumps({
        "state": "conflict", "since": 1.0, "paged": ["conflict"], "paged_msgs": {"conflict": "old words"}}))
    cf.outcome(T, "conflict", "new words")
    cf.outcome(T, "conflict", "new words")
    assert cf.pages() == ["old words|"]


def test_NEGATIVE_a_recovered_checkout_goes_quiet_and_closes_its_ticket(cf):
    cf.outcome(T, "conflict", "a")
    cf.outcome(T, "ok", "merged 1")
    cf.forward(48)
    cf.outcome(T, "ok", "level")
    assert len(cf.pages()) == 2 and cf.pages()[1].startswith("--recovered|checkout-follow conflict for live")


def test_NEGATIVE_a_target_that_never_pages_still_never_pages(cf):
    for _ in range(3):
        cf.outcome({**T, "page": False}, "diverged", "a")
        cf.forward(30)
    assert cf.pages() == []
