"""Tests for run_type_baseline.py (ASK-6015).

Fixtures under tests/fixtures/run_type_baseline are COPIES of the producer's own records
(Claude Code transcripts), trimmed in content only. The interactive one is the first
records of session c211af47 (kipi-system) plus one second request copied from its
assistant record with the model and token counts changed, so two models are priced.
The synthetic-only one is a real "<synthetic>" assistant record. Nothing here reads a
live ~/.claude path.

Hand-computed answers (not taken from the code under test):
  opus-5-5  request: in 2*$4 + out 588*$20 + read 34873*$0.2 + 1h write 85743*$4*2, per MTok
            = 0.000008 + 0.01176 + 0.0069746 + 0.685944 = 0.7046866
  sonnet-5-5 request: in 10*$2 + out 1000*$10 + read 100000*$0.1
            + 5m write 600*$2*1.25 + 1h write 400*$2*2 = 23120 / 1e6 = 0.02312
"""
import os
import shutil
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import run_type_baseline as b  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "run_type_baseline")
INTERACTIVE = os.path.join(FIX, "-Users-assafkipnis-projects-kipi-system", "c211af47-188f-44d5-a312-8c975b99ab6e.jsonl")
SYNTHETIC = os.path.join(FIX, "-Users-assafkipnis-synthetic-only", "aaaa0000-synthetic-only.jsonl")


def test_known_answer_context_first_and_class():
    row = b.build_row(INTERACTIVE, FIX)
    assert row["context_first"] == 120618  # 2 + 85743 cache write + 34873 cache read
    assert row["class"] == "interactive"


def test_three_records_one_message_id_count_as_one_request():
    row = b.build_row(INTERACTIVE, FIX)
    assert row["requests"] == 2  # opus (3 content-block records, one id) + the sonnet copy


def test_dollars_per_model_match_hand_computation():
    row = b.build_row(INTERACTIVE, FIX)
    assert row["usd"]["claude-opus-5-5"] == pytest.approx(0.7046866, abs=1e-9)
    assert row["usd"]["claude-sonnet-5-5"] == pytest.approx(0.02312, abs=1e-9)
    # opus-5-5 must not be priced as claude-opus-5 ($5 in / $0.50 read): the longest prefix wins
    assert b.price("claude-opus-5-5-20261101") == (4, 20, 0.2)
    assert b.price("claude-opus-5-20261101") == (5, 25, 0.5)


def test_component_split_sums_to_the_total():
    row = b.build_row(INTERACTIVE, FIX)
    assert sum(row["comp"].values()) == pytest.approx(sum(row["usd"].values()), abs=1e-9)
    assert row["comp"]["write"] == pytest.approx(0.685944 + 0.0031, abs=1e-9)


def test_parts_are_the_character_counts_of_the_first_request_shape():
    row = b.build_row(INTERACTIVE, FIX)
    assert set(row["parts"]) == {"system.prompt", "tools.builtin"}
    assert row["parts"]["system.prompt"] > 0 and row["parts"]["tools.builtin"] > 0


def test_synthetic_only_transcript_is_reported_unpriced_not_dropped_not_free():
    row = b.build_row(SYNTHETIC, FIX)
    assert row is not None, "a synthetic-only run vanished from the rows"
    assert row["requests"] == 0  # a synthetic stand-in is not an API call
    assert row["unpriced_requests"] == 1
    assert row["usd"] == {"UNPRICED:<synthetic>": 0}


def test_unknown_real_model_is_unpriced_too(tmp_path):
    import json
    src = [json.loads(line) for line in open(INTERACTIVE) if line.strip()]
    for r in src:
        if r.get("type") == "assistant":
            r["message"]["model"] = "claude-mystery-9"
    d = tmp_path / "-Users-x-proj"
    d.mkdir()
    f = d / "s.jsonl"
    f.write_text("".join(json.dumps(r) + "\n" for r in src))
    row = b.build_row(str(f), str(tmp_path))
    assert row["unpriced_requests"] == row["requests"] == 2
    assert list(row["usd"]) == ["UNPRICED:claude-mystery-9"]


def _copy_fixture(tmp_path):
    root = tmp_path / "projects"
    shutil.copytree(FIX, root)
    now = time.time()
    for d, _, ns in os.walk(root):
        for n in ns:
            os.utime(os.path.join(d, n), (now, now))
    return str(root)


def test_cli_table_flags_unpriced_and_filters_by_class(tmp_path, capsys):
    root = _copy_fixture(tmp_path)
    out = tmp_path / "rows.jsonl"
    assert b.main(["--root", root, "--since", "1", "--out", str(out), "--table"]) == 0
    text = capsys.readouterr().out
    assert "UNPRICED requests (model not in the price table, counted at $0 and flagged): 1" in text
    assert "120618" in text
    assert len(out.read_text().strip().splitlines()) == 2
    assert b.main(["--root", root, "--since", "1", "--class", "pr-reviewer", "--table"]) == 0
    assert "UNPRICED requests (model not in the price table, counted at $0 and flagged): 0" in capsys.readouterr().out


def test_cli_parts_table_prints_buckets(tmp_path, capsys):
    root = _copy_fixture(tmp_path)
    assert b.main(["--root", root, "--since", "1", "--parts"]) == 0
    text = capsys.readouterr().out
    assert "F_builtin_tools" in text and "fixed_system.prompt" in text
