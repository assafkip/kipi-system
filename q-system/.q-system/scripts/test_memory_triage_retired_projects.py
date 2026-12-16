"""Founder ruling 2026-12-16 on a closed client engagement: old, should be gone.

A memory note in a retired project's folder is HISTORY, named by the project and the ruling,
so the sweep stops counting it as an open rule. A live project's note is untouched. The list
is private (~/.config/kipi/retired-projects.json); this test uses a made-up project.
"""
import importlib.util
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("memory_triage", os.path.join(HERE, "memory_triage.py"))
mt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mt)

LIST = [{"name": "Example Client", "ruling": "founder: old, should be gone",
         "memory_slugs": ["-Users-x-projects-Example-client"]}]


def _use_list(tmp_path, monkeypatch):
    f = tmp_path / "retired.json"
    f.write_text(json.dumps(LIST))
    monkeypatch.setenv("KIPI_RETIRED_PROJECTS", str(f))


def test_a_listed_project_note_is_retired(tmp_path, monkeypatch):
    _use_list(tmp_path, monkeypatch)
    got = mt.retired_project("/Users/x/.claude/projects/-Users-x-projects-Example-client/memory/a.md")
    assert got and got["name"] == "Example Client"


def test_a_nested_folder_of_the_project_is_retired_too(tmp_path, monkeypatch):
    _use_list(tmp_path, monkeypatch)
    assert mt.retired_project(
        "/Users/x/.claude/projects/-Users-x-projects-Example-client-projects-sub/memory/b.md")


def test_control_a_live_project_note_is_not_retired(tmp_path, monkeypatch):
    _use_list(tmp_path, monkeypatch)
    assert mt.retired_project("/Users/x/.claude/projects/-Users-x-projects-live/memory/c.md") is None


def test_a_missing_list_retires_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_RETIRED_PROJECTS", str(tmp_path / "absent.json"))
    assert mt.retired_project("/Users/x/.claude/projects/-Users-x-projects-Example-client/memory/a.md") is None
