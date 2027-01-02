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
import json
import os
import shutil
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import run_type_baseline as b  # noqa: E402

_FIX_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "run_type_baseline")


def _materialize(src):
    """Copy the fixtures to a temp folder, naming each `*.jsonl.fixture` back to `*.jsonl`. why (ASK-6192
    round 2): instances ignore *.jsonl and refuse it at commit, so the skeleton tracks them under another
    name. The producer's code reads .jsonl, so the tests give it that."""
    import atexit
    import shutil
    import tempfile
    dst = tempfile.mkdtemp(prefix="run-type-baseline-")
    atexit.register(shutil.rmtree, dst, ignore_errors=True)
    for dirpath, _dirs, files in os.walk(src):
        for name in files:
            out = os.path.join(dst, os.path.relpath(dirpath, src))
            os.makedirs(out, exist_ok=True)
            shutil.copy(os.path.join(dirpath, name),
                        os.path.join(out, name[:-len(".fixture")] if name.endswith(".jsonl.fixture") else name))
    return dst


FIX = _materialize(_FIX_SRC)
INTERACTIVE = os.path.join(FIX, "-Users-example-projects-kipi-system", "c211af47-188f-44d5-a312-8c975b99ab6e.jsonl")
SYNTHETIC = os.path.join(FIX, "-Users-assafkipnis-synthetic-only", "aaaa0000-synthetic-only.jsonl")


def test_fixtures_are_tracked_under_the_fixture_suffix():
    """why (ASK-6192 round 3): verify_select maps a changed data file to the tests that NAME its
    exact basename. After the rename nothing named `*.jsonl.fixture`, so a change to one selected
    no test and fell back to the whole suite, which has a test red on main. Naming the two files
    here makes this file the owner, and also pins the rename: a `.jsonl` copy would be refused at
    commit in an instance."""
    for rel in (
        "-Users-example-projects-kipi-system/c211af47-188f-44d5-a312-8c975b99ab6e.jsonl.fixture",
        "-Users-assafkipnis-synthetic-only/aaaa0000-synthetic-only.jsonl.fixture",
    ):
        assert os.path.isfile(os.path.join(_FIX_SRC, rel)), rel
        assert not os.path.exists(os.path.join(_FIX_SRC, rel[: -len(".fixture")])), "a bare .jsonl is back"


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


def test_a_version_with_no_row_is_unpriced_and_every_routed_model_has_one():
    # PR 1805 review: claude-opus-5-6 had no row and was priced as claude-opus-5.
    assert b.price("claude-opus-5-9") is None
    assert b.price("claude-opus-5-9-20270101") is None
    assert b.price("claude-opus-5-6") == (4, 20, 0.2)
    table = json.loads((Path(b.__file__).resolve().parents[1] / "model-routing.json").read_text())
    assert [m for m in table["known_models"] if m not in b.PRICES] == []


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
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(now))
    for d, _, ns in os.walk(root):
        for n in ns:
            fp = os.path.join(d, n)
            # The window is by request timestamp now, so the copies must be dated now too:
            # the recorded fixtures age out of any fixed --since otherwise.
            rs = [json.loads(line) for line in open(fp)]
            for r in rs:
                if "timestamp" in r:
                    r["timestamp"] = stamp
            open(fp, "w").write("".join(json.dumps(r) + "\n" for r in rs))
            os.utime(fp, (now, now))
    return str(root)


def test_cli_table_flags_unpriced_and_filters_by_class(tmp_path, capsys):
    root = _copy_fixture(tmp_path)
    out = tmp_path / "rows.jsonl"
    assert b.main(["--root", root, "--since", "1", "--out", str(out), "--table"]) == 0
    text = capsys.readouterr().out
    assert "UNPRICED requests (model not in the price table, counted at $0 and flagged): 1" in text
    assert "120618" in text
    assert len(out.read_text().strip().splitlines()) == 2
    # the filter excludes every row here, and an empty result is refused (rc 1), not printed as $0
    assert b.main(["--root", root, "--since", "1", "--class", "pr-reviewer", "--table"]) == 1
    assert "UNPRICED requests" not in capsys.readouterr().out


def test_cli_parts_table_prints_buckets(tmp_path, capsys):
    root = _copy_fixture(tmp_path)
    assert b.main(["--root", root, "--since", "1", "--parts"]) == 0
    text = capsys.readouterr().out
    assert "F_builtin_tools" in text and "fixed_system.prompt" in text


def _fixture_at(tmp_path, days_ago, name="s.jsonl"):
    """Fixture copy with every record timestamp moved to `days_ago`, mtime left at now."""
    import datetime
    import json
    when = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    d = tmp_path / "projects" / "-Users-x-proj"
    d.mkdir(parents=True, exist_ok=True)
    f = d / name
    with open(INTERACTIVE) as src, open(f, "w") as out:
        for line in src:
            r = json.loads(line)
            if "timestamp" in r:
                r["timestamp"] = when
            out.write(json.dumps(r) + "\n")
    return str(tmp_path / "projects"), str(f)


def test_window_is_by_request_timestamp_not_file_mtime(tmp_path):
    # PR #951 F1: a 61-day-old request in a file touched now was priced inside a 7-day window.
    root, _ = _fixture_at(tmp_path, 61)
    assert b.collect(root, 7) == []  # the only requests are 61 days old: nothing in window
    root2, _ = _fixture_at(tmp_path / "new", 1)
    rows = b.collect(root2, 7)
    assert len(rows) == 1 and rows[0]["requests"] == 2


def test_window_keeps_in_window_requests_of_a_mixed_file(tmp_path):
    import datetime
    import json
    root, f = _fixture_at(tmp_path, 1)
    recs = [json.loads(line) for line in open(f)]
    old = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    for r in recs:  # push the opus request (3 records, one id) out of the window
        if r.get("type") == "assistant" and "opus" in r["message"].get("model", ""):
            r["timestamp"] = old
    open(f, "w").write("".join(json.dumps(r) + "\n" for r in recs))
    row = b.collect(root, 7)[0]
    assert row["requests"] == 1
    assert "claude-opus-5-5" not in row["usd"]
    assert row["usd"]["claude-sonnet-5-5"] == pytest.approx(0.02312, abs=1e-9)


def test_half_written_last_line_keeps_the_run(tmp_path, capsys):
    root, f = _fixture_at(tmp_path, 1)
    with open(f, "a") as fh:
        fh.write('{"type":"assistant","message":{"id":"msg_x","model":"claude-opus-5-5","usa')
    row = b.build_row(f, root)
    assert row["requests"] == 2 and row["skipped_lines"] == 1
    assert "SKIPPED-LINES" in capsys.readouterr().err


def test_torn_multibyte_tail_keeps_the_run_and_the_walk(tmp_path):
    # A read racing an append can cut a UTF-8 character in half. Before ASK-6015
    # round 3 that raised UnicodeDecodeError out of collect() and aborted the whole
    # walk (PR #951 round-2 review, sp-a6c7ae50).
    root, f = _fixture_at(tmp_path, 1)
    with open(f, "ab") as fh:
        fh.write('{"type":"assistant","note":"café'.encode("utf-8")[:-1])
    row = b.build_row(f, root)
    assert row is not None and row["requests"] == 2 and row["skipped_lines"] == 1
    assert len(b.collect(root, 7)) == 1


def test_zero_rows_exits_nonzero(tmp_path, capsys):
    assert b.main(["--root", str(tmp_path / "nope"), "--since", "7", "--table"]) == 1
    root = _copy_fixture(tmp_path)
    assert b.main(["--root", root, "--since", "1", "--class", "pr-reviewr", "--table"]) == 1


def test_claude_desktop_entrypoint_is_interactive(tmp_path):
    import json
    root, f = _fixture_at(tmp_path, 1)
    recs = [json.loads(line) for line in open(f)]
    for r in recs:
        if "entrypoint" in r:
            r["entrypoint"] = "claude-desktop"
    open(f, "w").write("".join(json.dumps(r) + "\n" for r in recs))
    assert b.build_row(f, root)["class"] == "interactive"


def test_no_tracked_fixture_ends_in_jsonl():
    """ASK-6192 round 2. Instances ignore *.jsonl and their pre-commit blocked-paths check refuses it, so a
    tracked .jsonl fixture makes every fleet sync fail at the commit step (consulting, [client], acme and
    the lawyer repo, 2026-12-02: 'BLOCK: these paths should not be committed'). Fixtures ship as
    .jsonl.fixture and the tests copy them to .jsonl in a temp folder."""
    import subprocess
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
    tracked = subprocess.run(["git", "-C", root, "ls-files", "q-system/.q-system/tests/fixtures"],
                             capture_output=True, text=True, timeout=30).stdout.split()
    assert tracked, "control: the fixtures folder must list files, or this test proves nothing"
    assert [t for t in tracked if t.endswith(".jsonl")] == []


def test_no_fixture_names_a_client_case_or_the_consulting_checkout():
    """ASK-6192 round 2, review of #980: the 'synthetic' fixture carried a real client engagement folder
    (a path ending in the case name), a crawl command and a source URL. kipi-system is public and its
    fixtures cannot name the machine or a client. Scrubbed fields are replaced with placeholders; the tests
    use only model, request counts and usage from the record."""
    import json
    # No client name in this list (ASK-6264): the first version listed the case's client here,
    # so the guard against the leak published the name on main. The checkout path marker catches
    # the leak class; the name itself is caught by client-name-guard.py from the private token list.
    banned = ("/projects/consulting", "encyclopedia.ushmm.org", "q-investigate")
    seen = 0
    for dirpath, _dirs, files in os.walk(_FIX_SRC):
        for name in files:
            text = open(os.path.join(dirpath, name), encoding="utf-8").read()
            seen += 1
            for needle in banned:
                assert needle not in text, "%s names %r" % (name, needle)
    assert seen >= 2, "control: the walk must see both fixtures or this proves nothing"
    # control: the detector fires on a planted string
    assert any(n in "cd /projects/consulting/projects/x" for n in banned)
