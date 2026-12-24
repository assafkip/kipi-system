"""Declared data readers in verify_select.py (ASK-6876).

Scar: PR #857 changed q-consult/voice/exemplars.jsonl. The commit door picked
150 test files and missed test_email_voice_loop.py, which reaches the corpus
through email_voice_loop.email_rows() and pinned the eligible-email count. The
reviewer caught it; the selector never would have. Every test here builds its
own throwaway git repo under tmp_path; no live tree is read.
"""
from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "verify_select.py"
_spec = importlib.util.spec_from_file_location("verify_select_under_test", SRC)
vs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vs)

SUITE = "q-consult"


def _repo(tmp_path: Path, readers: str | None) -> Path:
    files = {
        "voice/exemplars.jsonl": '{"id": "email-1"}\n',
        "pipeline/__init__.py": "",
        # Reads the corpus. Its test never names the data file.
        "pipeline/email_voice_loop.py": 'CORPUS = "voice/exemplars.jsonl"\n',
        "pipeline/tests/test_email_voice_loop.py":
            "from pipeline import email_voice_loop\n\ndef test_x():\n    assert email_voice_loop\n",
        # Names the data file, so plain one-hop selection finds it.
        "pipeline/tests/test_corpus_shape.py":
            'P = "voice/exemplars.jsonl"\n\ndef test_y():\n    assert P\n',
        "pipeline/unrelated.py": "X = 1\n",
        "pipeline/tests/test_unrelated.py":
            "from pipeline import unrelated\n\ndef test_z():\n    assert unrelated.X\n",
    }
    if readers is not None:
        files[".verify-readers"] = readers
    for rel, body in files.items():
        p = tmp_path / SUITE / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    return tmp_path


DECL = "voice/*.jsonl pipeline/email_voice_loop.py  # the corpus readers\n"


def _select(root: Path, door: str):
    return vs.select(str(root), SUITE, [f"{SUITE}/voice/exemplars.jsonl"], door=door)


def test_declared_reader_selects_its_importers_at_both_doors(tmp_path):
    root = _repo(tmp_path, DECL)
    for door in ("staged", "changed"):
        mode, chosen, why = _select(root, door)
        assert mode == "select", why
        assert "pipeline/tests/test_email_voice_loop.py" in chosen, (door, why)
        assert "pipeline/tests/test_corpus_shape.py" in chosen, (door, why)
        # A declared reader adds its importers, not the world.
        assert "pipeline/tests/test_unrelated.py" not in chosen, (door, why)


def test_without_the_map_the_reader_test_is_missed(tmp_path):
    # Negative control: this is the PR #857 miss. If it ever selects the loop
    # test without a map, the map has stopped being the thing doing the work.
    root = _repo(tmp_path, None)
    mode, chosen, why = _select(root, "staged")
    assert mode == "select", why
    assert "pipeline/tests/test_email_voice_loop.py" not in chosen


def test_declared_readers_own_a_path_no_test_names(tmp_path):
    # ASK-7947: the readers declaration is the ownership, so a generated note
    # does not fall through to the generic fallback's unrelated tests.
    root = _repo(tmp_path, DECL)
    p = tmp_path / SUITE / "voice" / "drafts.jsonl"
    p.write_text("{}\n")
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    for door in ("staged", "changed"):
        mode, chosen, why = vs.select(str(root), SUITE, [f"{SUITE}/voice/drafts.jsonl"], door=door)
        assert mode == "select", (door, why)
        assert "pipeline/tests/test_email_voice_loop.py" in chosen, (door, why)
        assert not any("fallback:" in w for w in why), (door, why)


def test_a_path_no_reader_declares_still_reaches_the_fallback(tmp_path):
    # The other side of ASK-7947: readers own only the paths their glob matches.
    root = _repo(tmp_path, DECL)
    p = tmp_path / SUITE / "memory" / "weekly" / "2026-W52.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# note\n")
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    for door in ("staged", "changed"):
        mode, chosen, why = vs.select(
            str(root), SUITE, [f"{SUITE}/memory/weekly/2026-W52.md"], door=door)
        assert mode == "full", (door, why)
        assert any("fallback:" in w for w in why), (door, why)


def test_a_reader_no_test_imports_owns_nothing(tmp_path):
    # In a commit with another file, that file's tests must not hide that this path has none.
    root = _repo(tmp_path, "voice/*.jsonl pipeline/lonely.py\n")
    for rel in ("pipeline/lonely.py", "voice/drafts.jsonl"):
        (tmp_path / SUITE / rel).write_text("")
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    mode, _chosen, why = vs.select(
        str(root), SUITE, [f"{SUITE}/voice/drafts.jsonl", f"{SUITE}/pipeline/unrelated.py"], door="changed")
    assert mode == "full" and any("fallback:" in w for w in why), why


def test_a_stale_reader_runs_the_full_suite(tmp_path):
    root = _repo(tmp_path, "voice/*.jsonl pipeline/gone.py\n")
    mode, chosen, why = _select(root, "staged")
    assert mode == "full" and chosen == []
    assert any("gone.py is missing" in w for w in why), why


def test_a_path_the_glob_does_not_match_is_unaffected(tmp_path):
    root = _repo(tmp_path, DECL)
    mode, chosen, why = vs.select(str(root), SUITE, [f"{SUITE}/pipeline/unrelated.py"], door="staged")
    assert mode == "select"
    assert chosen == ["pipeline/tests/test_unrelated.py"], why


def test_a_config_above_the_suite_runs_it_in_full(tmp_path):
    # sp-ae9c1e74: the suite inherits a repo-root pytest.ini.
    root = _repo(tmp_path, DECL)
    staged = ["pytest.ini", f"{SUITE}/pipeline/unrelated.py"]
    assert vs.select(str(root), SUITE, staged, door="staged")[0] == "full"
    # A config in a sibling tree does not govern this suite.
    sibling = ["other/pytest.ini", f"{SUITE}/pipeline/unrelated.py"]
    assert vs.select(str(root), SUITE, sibling, door="staged")[0] == "select"


def test_reader_file_parsing_skips_comments_and_bad_lines(tmp_path):
    (tmp_path / SUITE).mkdir()
    (tmp_path / SUITE / ".verify-readers").write_text(
        "# header\n\nlonely-glob-with-no-module\nvoice/*.jsonl a.py b.py # tail\n")
    assert vs.read_readers(str(tmp_path), SUITE) == [("voice/*.jsonl", ["a.py", "b.py"])]
    assert vs.declared_readers_for("voice/x.jsonl", [("voice/*.jsonl", ["a.py"]), ("*", ["a.py", "c.py"])]) == ["a.py", "c.py"]
