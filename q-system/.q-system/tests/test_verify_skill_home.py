"""The repo's verify skill lives in .claude/skills/verify, and nothing else does (ASK-7958).

Enforcer for RULE-2026-12-23-VERIFYHOME in .claude/rules/folder-structure.md.

Why there: a cloud session clones the repo and loads its .claude/skills. It loads no
marketplace plugin and no home folder, so the same skill shipped as a plugin is absent
in the cloud. Why only that one: .claude/skills is the pre-plugin location, and
kipi-migrate.py removes old copies from it. Before ASK-7958 it removed the whole folder.
"""
import importlib.util
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SKILLS = REPO / ".claude" / "skills"


def load_migrate():
    spec = importlib.util.spec_from_file_location("kipi_migrate_7958", REPO / "kipi-migrate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def foreign_skills(skills_dir):
    return sorted(p.name for p in skills_dir.iterdir() if p.name != "verify")


def test_verify_is_the_only_skill_in_the_folder():
    assert foreign_skills(SKILLS) == []


def test_the_check_names_a_second_skill(tmp_path):
    (tmp_path / "verify").mkdir()
    (tmp_path / "council").mkdir()
    assert foreign_skills(tmp_path) == ["council"]


def test_the_skill_has_the_frontmatter_that_makes_it_load():
    head = re.match(r"---\n(.*?)\n---\n", (SKILLS / "verify" / "SKILL.md").read_text(), re.S)
    assert head, "no frontmatter"
    assert re.search(r"^name: verify$", head.group(1), re.M)
    assert re.search(r"^description: \S.{40,}$", head.group(1), re.M)


def instance_with_skills(tmp_path):
    skills = tmp_path / "instance" / ".claude" / "skills"
    for name in ("verify", "council"):
        (skills / name).mkdir(parents=True)
        (skills / name / "SKILL.md").write_text(name)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.md").write_text("not ours")
    (skills / "linked").symlink_to(outside)
    return skills, outside


def run_struct(tmp_path, monkeypatch, dry_run):
    """phase_struct, the real caller, with git kept out of it."""
    m = load_migrate()
    root = tmp_path / "instance"
    (root / ".git").mkdir()
    (root / "q-system").mkdir()
    (root / ".githooks").mkdir()
    monkeypatch.setattr(m.subprocess, "run", lambda *a, **k: None)
    m.phase_struct(m.MigrationContext(str(root), dry_run=dry_run))


def test_migrate_keeps_verify_and_removes_old_copies(tmp_path, monkeypatch):
    skills, outside = instance_with_skills(tmp_path)
    run_struct(tmp_path, monkeypatch, dry_run=False)
    assert sorted(p.name for p in skills.iterdir()) == ["verify"]
    assert (skills / "verify" / "SKILL.md").read_text() == "verify"
    assert (outside / "keep.md").exists(), "a link was followed"


def test_migrate_dry_run_removes_nothing(tmp_path, monkeypatch):
    skills, _ = instance_with_skills(tmp_path)
    run_struct(tmp_path, monkeypatch, dry_run=True)
    assert sorted(p.name for p in skills.iterdir()) == ["council", "linked", "verify"]


@pytest.mark.parametrize("linked", [".claude", ".claude/skills"])
def test_migrate_leaves_a_linked_folder_alone(tmp_path, monkeypatch, capsys, linked):
    # Review of PR 1563: a link at the folder itself was followed, and every skill but
    # verify was deleted from wherever it pointed.
    outside = tmp_path / "outside"
    council = outside / ("skills" if linked == ".claude" else "") / "council"
    council.mkdir(parents=True)
    (council / "SKILL.md").write_text("not ours")
    link = tmp_path / "instance" / linked
    link.parent.mkdir(parents=True)
    link.symlink_to(outside)
    run_struct(tmp_path, monkeypatch, dry_run=False)
    assert (council / "SKILL.md").read_text() == "not ours"
    assert ".claude/skills/ is reached through a link" in capsys.readouterr().out
