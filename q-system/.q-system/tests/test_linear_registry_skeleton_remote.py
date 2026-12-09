#!/usr/bin/env python3
"""The skeleton row's pinned remote reaches the worker's reach report (ASK-6627).

SCAR: 2026-12-09 the worker logged "297 ready-shaped issue(s) REFUSED by preflight
... kipi-system (remote,credentials,branch-protection)". The skeleton row pins its
remote under a top-level `remote`, registry_facts read only `dispatch.expected_remote`,
so the row went to repo-preflight.sh with an empty remote and failed three checks
that all derive from it. The dispatcher never preflights its home repo, so it was a
false alarm that hid a real count of reachable work.

NEVER A LIVE PATH: a tmp registry, no network.
"""
import importlib.util
import json
import pathlib

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"
spec = importlib.util.spec_from_file_location("linear_registry", SCRIPTS / "linear_registry.py")
lr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lr)


def _facts(tmp_path, skeleton, instances=()):
    home = tmp_path / "home"
    home.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    skeleton = dict(skeleton, path=str(home))
    insts = [dict(i, path=str(other)) for i in instances]
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps({"skeleton": skeleton, "instances": insts}))
    return lr.registry_facts(str(reg), str(home))["local_repos"]


def test_skeleton_top_level_remote_is_carried(tmp_path):
    rows = _facts(tmp_path, {"remote": "https://example.test/o/home.git", "linear_project": "home"})
    assert rows[0]["remote"] == "https://example.test/o/home.git"


def test_dispatch_pin_wins_over_top_level_remote(tmp_path):
    rows = _facts(tmp_path, {"remote": "https://example.test/o/a.git", "linear_project": "home",
                             "dispatch": {"expected_remote": "https://example.test/o/b.git"}})
    assert rows[0]["remote"] == "https://example.test/o/b.git"


def test_instance_without_a_pin_stays_unpinned(tmp_path):
    # An instance row's top-level remote is not a dispatch consent; only the skeleton's is.
    rows = _facts(tmp_path, {"linear_project": "home"},
                  [{"linear_project": "inst", "remote": "https://example.test/o/inst.git"}])
    assert [r["remote"] for r in rows if r["project"] == "inst"] == [""]


def test_unpinned_skeleton_remote_is_empty_string_not_none(tmp_path):
    # None would be join()ed into the worker's reach rows and erase its report lines.
    rows = _facts(tmp_path, {"linear_project": "home"})
    assert rows[0]["remote"] == ""
