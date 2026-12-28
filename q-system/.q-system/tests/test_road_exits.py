"""The break-glass hatch closes itself (ASK-3829, step C2). `gh` is a stand-in."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "q-system/.q-system/scripts"
HATCH = SCRIPTS / "break-glass-main-protection.sh"

GH = """#!/bin/bash
case "$*" in
  *DELETE*) [ ! -e "$BOX/refuse" ] && [ ! -e "$BOX/no-open" ] || exit 1; echo false > "$BOX/state"
            [ ! -e "$BOX/late" ] || rm "$BOX/due" ;;
  *POST*) [ ! -e "$BOX/refuse" ] && [ ! -e "$BOX/no-close" ] || exit 1; echo true > "$BOX/state"
          [ ! -e "$BOX/newer" ] || cp "$BOX/newer" "$BOX/due" ;;
  *) cat "$BOX/state" ;;
esac
"""


@pytest.fixture()
def hatch(tmp_path):
    for name, text in (("gh", GH), ("notify", "#!/bin/bash\necho \"$1\" >> \"$BOX/told\"\n")):
        (tmp_path / name).write_text(text)
        (tmp_path / name).chmod(0o755)
    (tmp_path / "state").write_text("true\n")
    env = {**os.environ, "BOX": str(tmp_path), "PATH": f"{tmp_path}:{os.environ['PATH']}", "BREAK_GLASS_REPO": "o/r",
           "BREAK_GLASS_LEDGER": str(tmp_path / "ledger.jsonl"), "BREAK_GLASS_DUE": str(tmp_path / "due"), "KIPI_NOTIFY": str(tmp_path / "notify"),
           "BREAK_GLASS_POLL_SECONDS": "1"}

    def run(*args, seconds="3600"):
        done = subprocess.run(["bash", str(HATCH), *args], env={**env, "BREAK_GLASS_OPEN_SECONDS": seconds},
                              capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
        run.said = done.stdout + done.stderr
        return done.returncode
    run.state = lambda: (tmp_path / "state").read_text().strip()
    run.told = lambda: (tmp_path / "told").read_text() if (tmp_path / "told").exists() else ""
    run.closed = lambda: (tmp_path / "ledger.jsonl").read_text().count('"action":"on"')
    run.due, run.box = tmp_path / "due", tmp_path
    yield run
    if run.due.is_file():
        run.due.unlink()   # the waiting closer ends when its file is gone


def until(what, seconds=20):
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end:
        time.sleep(0.2)
    return what()


def test_the_open_hatch_closes_itself_and_says_so(hatch):
    assert hatch("off", "the judge is down", seconds="4") == 0
    # The alert is the closer's last act. This test waited for the due file, which goes first, and then
    # read the ledger and the alert before they were written: red in about 2 runs of 8.
    assert until(lambda: "CLOSED" in hatch.told())
    assert (hatch.state(), hatch.closed(), hatch.due.exists()) == ("true", 1, False)


def test_it_is_open_for_an_hour_and_never_longer(hatch):
    for asked in ("3600", "999999", "soon"):
        assert hatch("off", "the judge is down", seconds=asked) == 0
        assert 3500 < int(hatch.due.read_text()) - time.time() <= 3600
        assert hatch.state() == "false"


def test_closed_by_hand_it_is_not_closed_a_second_time(hatch):
    assert hatch("off", "the judge is down", seconds="3") == 0 and hatch("on") == 0
    assert not hatch.due.exists()
    time.sleep(5)
    assert hatch.closed() == 1


def test_a_closing_that_github_refuses_is_told_once_and_tried_again(hatch):
    assert hatch("off", "the judge is down", seconds="4") == 0
    (hatch.box / "refuse").touch()
    assert until(lambda: "STILL OPEN" in hatch.told())
    time.sleep(2.5)   # two more tries
    assert hatch.told().count("STILL OPEN") == 1 and hatch.state() == "false"
    (hatch.box / "refuse").unlink()
    assert until(lambda: "CLOSED" in hatch.told()) and hatch.state() == "true"


def test_an_opening_that_github_refused_is_not_announced_as_a_closing(hatch):
    (hatch.box / "no-open").touch()
    assert hatch("off", "the judge is down", seconds="3") == 1 and not hatch.due.exists()
    time.sleep(4.5)
    assert hatch.told() == ""


def test_after_a_restart_of_the_mac_the_next_hourly_run_closes_it(hatch):
    (hatch.box / "state").write_text("false\n")
    hatch.due.write_text(str(int(time.time()) + 600))
    assert hatch("close-overdue") == 0 and hatch.state() == "false"
    hatch.due.write_text(str(int(time.time()) - 5))
    (hatch.box / "refuse").touch()
    assert hatch("close-overdue") != 0 and hatch.due.exists()   # GitHub said no: asked again next time
    assert "STILL OPEN" in hatch.told()
    (hatch.box / "refuse").unlink()
    assert hatch("close-overdue") == 0 and hatch.state() == "true" and not hatch.due.exists()


def test_an_open_hatch_keeps_its_end_when_a_second_off_fails_or_a_newer_one_comes(hatch):
    assert hatch("off", "first") == 0
    (hatch.box / "refuse").touch()
    first = hatch.due.read_text()
    assert hatch("off", "second", seconds="1800") == 1 and hatch.due.read_text() == first
    (hatch.box / "refuse").unlink()
    (hatch.box / "newer").write_text("99999999999\n")
    assert hatch("on") == 0 and hatch.due.read_text() == "99999999999\n"   # that one belongs to the newer off


def test_when_the_closer_was_already_there_the_hatch_does_not_stay_open(hatch):
    (hatch.box / "late").touch()   # the Mac slept in the middle of `off`: the closer closed first and ended
    assert hatch("off", "the judge is down") == 2
    assert hatch.state() == "true" and "REFUSING" in hatch.said
    (hatch.box / "no-close").touch()   # and with that closing refused, the hourly run still finds it
    assert hatch("off", "the judge is down") == 3 and hatch.state() == "false"
    (hatch.box / "no-close").unlink()
    assert hatch("close-overdue") == 0 and hatch.state() == "true"


def test_a_hatch_that_could_not_close_itself_is_not_opened(hatch):
    hatch.due.mkdir()
    assert hatch("off", "the judge is down") == 2
    assert hatch.state() == "true" and "REFUSING" in hatch.said


def test_the_hourly_run_closes_an_overdue_hatch_and_a_dry_run_does_not(monkeypatch, tmp_path):
    monkeypatch.setenv("KIPI_PR_OWNER_STATE", str(tmp_path / "state.json"))
    spec = importlib.util.spec_from_file_location("pr_owner_hatch", SCRIPTS / "pr-owner.py")
    owner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(owner)
    ran = []
    monkeypatch.setattr(owner, "run", lambda argv, **_: ran.append(argv) or (0, "", ""))
    monkeypatch.setattr(owner, "floor_desc", lambda: "")   # the run ends right after the hatch
    owner._run([])
    assert ran == []
    owner._run(["--apply"])
    assert ran == [["bash", str(HATCH), "close-overdue"]]
    # the rest of the run is fine, and the hatch alone makes it a failed one
    for name, answer in (("floor_desc", "x"), ("fleet_repos", ([("r", str(tmp_path), "")], "")), ("sync_repos", []),
                         ("archive_guard", HATCH), ("archived", True)):
        monkeypatch.setattr(owner, name, lambda *_, answer=answer: answer)
    assert owner._run(["--apply"]) == 0
    monkeypatch.setattr(owner, "run", lambda argv, **_: (1, "", "STILL OFF"))
    assert owner._run(["--apply"]) == 2
