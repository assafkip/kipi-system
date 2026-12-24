"""ASK-7405: the daily list of missing setup parts, and `kipi new` with the setup.

Every repository here is made in tmp_path; no registered project, GitHub or real home is read.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "q-system/.q-system/scripts"
sys.path.insert(0, str(SCRIPTS))
import setup_parts  # noqa: E402

GIT_ID = ("-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "core.hooksPath=/dev/null")


def git(repo: Path, *a: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True).stdout


def put(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def commit(repo: Path, msg: str = "c") -> None:
    git(repo, "add", "-A")
    git(repo, *GIT_ID, "commit", "-q", "-m", msg)


@pytest.fixture
def fleet(tmp_path):
    """A skeleton whose shared files moved on once, and a project still on the first version."""
    skel, proj = tmp_path / "skel", tmp_path / "proj"
    for f in setup_parts.SHARED:
        put(skel / f, "# v1\n")
    git(tmp_path, "init", "-q", "-b", "main", str(skel))
    commit(skel)
    git(tmp_path, "clone", "-q", str(skel), str(proj))
    for f in setup_parts.SHARED:
        put(skel / f, "# v2\n")
    commit(skel, "v2")
    return tmp_path / "home", skel, proj


def state(home: Path) -> dict:
    return json.loads((home / setup_parts.STATE_REL).read_text())["projects"]


def snapshot(repo: Path) -> dict:
    return {str(p.relative_to(repo)): p.read_bytes() for p in repo.rglob("*") if p.is_file()}


def test_missing_parts_are_named_with_the_repair_and_the_project_is_only_read(fleet):
    home, skel, proj = fleet
    before = snapshot(proj)
    lines = setup_parts.report(home, skel, [("proj", proj)], today="2026-12-24")
    assert lines[0].startswith("SETUP 0 of 1 projects") and lines[1].startswith("  miss proj: 0 of ")
    row = state(home)["proj"]
    assert row["shared files here"]["next"] == setup_parts.SYNC
    assert row["shared files here"]["why"].count("older") == len(setup_parts.SHARED)
    assert row["commit check"]["why"] == "no lefthook.yml"
    assert all(v["next"] for v in row.values() if v["ok"] is False)
    assert snapshot(proj) == before


def test_the_first_missing_day_stays_until_the_part_is_there(fleet):
    home, skel, proj = fleet
    setup_parts.report(home, skel, [("proj", proj)], today="2026-12-24")
    lines = setup_parts.report(home, skel, [("proj", proj)], today="2026-12-27")
    assert "commit check (since 2026-12-24)" in lines[1]
    git(proj, *GIT_ID, "pull", "-q")
    lines = setup_parts.report(home, skel, [("proj", proj)], today="2026-12-28")
    assert "there again: shared files here, shared files on GitHub" in lines[1]
    assert state(home)["proj"]["shared files here"]["ok"] is True


def test_a_day_the_project_cannot_be_read_does_not_restart_the_age(fleet):
    home, skel, proj = fleet

    def run(day):
        return setup_parts.report(home, skel, [("proj", proj)], today=day)[1]
    run("2026-12-24")
    proj.rename(proj.with_name("away"))
    assert run("2026-12-25").startswith("  gone proj")
    proj.with_name("away").rename(proj)
    (proj / ".git").rename(proj / "git-away")
    assert "not read: shared files here" in run("2026-12-26")
    (proj / "git-away").rename(proj / ".git")
    line = run("2026-12-27")
    assert "commit check (since 2026-12-24)" in line and "shared files here (since 2026-12-24)" in line


def test_no_answer_from_github_is_not_a_missing_part(fleet, tmp_path, monkeypatch):
    home, skel, proj = fleet
    put(tmp_path / "bin/gh", "#!/bin/sh\necho \"$GH_SAYS\" >&2\nexit 1\n")
    (tmp_path / "bin/gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    git(proj, "remote", "set-url", "origin", "https://github.com/example/none.git")
    for says, ok in (("connection reset", None), ("HTTP 404: Branch not protected", False)):
        monkeypatch.setenv("GH_SAYS", says)
        setup_parts.report(home, skel, [("proj", proj)])
        assert state(home)["proj"]["review required"]["ok"] is ok, says


def test_seed_and_install_leave_what_the_project_has(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q", str(tmp_path / "p"))
    p = tmp_path / "p"
    shutil.copytree(ROOT / "plugins/prd-os/scripts", p / "plugins/prd-os/scripts")
    put(p / "lefthook.yml", "own: 1\n")
    assert setup_parts.seed(p) == []
    assert (p / "lefthook.yml").read_text() == "own: 1\n" and (p / ".verify-suites").is_file()
    put(tmp_path / "lefthook", "#!/bin/sh\necho '# lefthook' > .git/hooks/pre-commit\n")
    (tmp_path / "lefthook").chmod(0o755)
    monkeypatch.setenv("KIPI_LEFTHOOK_BIN", str(tmp_path / "lefthook"))
    put(p / ".git/hooks/pre-commit", "own hook\n")
    assert "other code" in setup_parts.install_commit_check(p)
    assert (p / ".git/hooks/pre-commit").read_text() == "own hook\n"


def test_the_daily_run_prints_the_list_and_keeps_its_exit_code(tmp_path):
    from test_new_setup_check import _fleet, _run
    home, skel, inst = _fleet(tmp_path, new=True)
    full = _run(home, skel)
    assert full.returncode == 0 and "\nSETUP 0 of 2 projects" in full.stdout, full.stdout + full.stderr
    one = _run(home, skel, "--repo", str(inst))
    assert one.returncode == 0 and "SETUP" not in one.stdout


def test_kipi_new_makes_a_project_with_every_file_part_and_the_check_on(tmp_path):
    skel, proj, home = tmp_path / "skel", tmp_path / "proj", tmp_path / "home"
    home.mkdir()
    put(skel / "q-system/CLAUDE.md", "x\n")
    for f in (*setup_parts.SHARED, "q-system/.q-system/scripts/setup_parts.py",
              "q-system/.q-system/scripts/skeleton_bytes.py", "kipi-new-instance.sh", "settings-template.json", ".gitignore"):
        (skel / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / f, skel / f)
    shutil.copytree(ROOT / "plugins/prd-os/scripts", skel / "plugins/prd-os/scripts", dirs_exist_ok=True)
    put(skel / "q-system/.q-system/scripts/propagation-leak-gate.py", "print('propagation leak gate: clean')\n")
    put(skel / "remote-coverage-check.py", "")
    put(skel / "instance-registry.json", '{"instances": []}')
    git(tmp_path, "init", "-q", "-b", "main", str(skel))
    commit(skel)
    put(tmp_path / "lefthook", "#!/bin/sh\ngit log -1 --format=%s > seeded\necho '# lefthook' > .git/hooks/pre-commit\n")
    (tmp_path / "lefthook").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(HOME=str(home), KIPI_LOCAL_ONLY="1", KIPI_LOCAL_ONLY_REASON="test",
               KIPI_LEFTHOOK_BIN=str(tmp_path / "lefthook"), GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t.invalid")
    r = subprocess.run(["bash", str(skel / "kipi-new-instance.sh"), str(proj), "proj"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    tracked = git(proj, "ls-files").split("\n")
    for f in ("lefthook.yml", ".verify-suites", ".prd-os/config.json", "q-system/.q-system/verify.sh"):
        assert f in tracked, f
    # On only after the first commit: that one holds files kipi-system has already checked.
    assert (proj / "seeded").read_text().startswith("Seed kipi-system")
    got = setup_parts.parts(proj, skel)
    assert {k: got[k][0] for k in ("shared files here", "commit check", "test list", "PRD OS")} == \
        {"shared files here": True, "commit check": True, "test list": True, "PRD OS": True}
    (proj / ".git/hooks/pre-commit").unlink()
    assert setup_parts.parts(proj, skel)["commit check"][0] is False   # declared is not installed
