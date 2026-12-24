"""ASK-6034: a fleet build cannot apply a proposal to the live home folder, and everyone else still can.

The engine is asked with a made-up home. Temp folders are allowed on purpose, so the test moves the
temp folder aside; without that every case here would pass by being under it.
"""
import importlib.util
import tempfile
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1] / "scripts" / "apply_claude_changes.py"
spec = importlib.util.spec_from_file_location("apply_engine_build_root", ENGINE)
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """home, a main checkout, and the build's linked worktree, with the caller standing in the worktree."""
    for d in ("home/.claude", "main/.git", "main/.claude", "build/.claude", "build/deep/er", "tmp"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "build/.git").write_text("gitdir: elsewhere\n")
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    monkeypatch.setattr(engine, "__file__", str(tmp_path / "main/engine.py"))
    monkeypatch.setenv("KIPI_DISPATCHED_ISSUE", "ASK-1")
    monkeypatch.chdir(tmp_path / "build/deep/er")
    return tmp_path


def test_a_build_is_refused_at_the_home_folder_with_the_reason(world):
    with pytest.raises(engine.Refusal, match="not the build's to repair"):
        engine.refuse_outside_a_build(str(world / "home"))


def test_a_build_is_refused_at_a_main_checkout_even_when_it_stands_there(world, monkeypatch):
    monkeypatch.chdir(world / "main")
    with pytest.raises(engine.Refusal):
        engine.refuse_outside_a_build(str(world / "main"))


def test_a_link_in_the_tree_does_not_lead_out_of_it(world):
    (world / "build/link").symlink_to(world / "home")
    with pytest.raises(engine.Refusal):
        engine.refuse_outside_a_build(str(world / "build/link"))


def test_a_folder_whose_name_begins_like_the_tree_is_not_the_tree(world):
    (world / "build-2/.claude").mkdir(parents=True)
    with pytest.raises(engine.Refusal):
        engine.refuse_outside_a_build(str(world / "build-2"))


@pytest.mark.parametrize("root", ["build", "tmp"])
def test_a_build_still_applies_in_its_own_tree_and_in_a_temp_folder(world, root):
    engine.refuse_outside_a_build(str(world / root))


def test_a_person_or_a_session_still_applies_at_home(world, monkeypatch):
    monkeypatch.delenv("KIPI_DISPATCHED_ISSUE")
    engine.refuse_outside_a_build(str(world / "home"))


@pytest.mark.parametrize("args", [["no-such.json"], ["--mirror-logins"]])
def test_both_roads_of_the_script_ask_before_anything_else(world, args):
    with pytest.raises(engine.Refusal, match="works in its own tree only"):
        engine.main([*args, "--root", str(world / "home")])
