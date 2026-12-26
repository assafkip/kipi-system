"""review-wait.py: minutes from tests green to the verdict (ASK-7973).

The rows are the shapes GitHub gave on 2026-12-24 for PRs 1699, 1508 and 1576. No network: `gh` is
a stand-in on PATH, and the review files are in tmp_path.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "review-wait.py"
spec = importlib.util.spec_from_file_location("review_wait", SCRIPT)
rw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rw)

FLOOR = "no reviewer verdict at this head (floor: absent is not approved)"


def z(minute):
    return f"2026-12-24T{18 + minute // 60:02d}:{minute % 60:02d}:00Z"


def check(name, done, conclusion="success", started=0):
    return {"name": name, "conclusion": conclusion, "started_at": z(started), "completed_at": done and z(done)}


def status(state, minute, text="APPROVE", context=rw.CONTEXT):
    return {"context": context, "state": state, "created_at": z(minute), "description": text}


def head(green, verdict=None, pushed=0, reads=(), unread=False):
    return {"sha": "a" * 40, "green": green, "verdict": verdict, "word": verdict and "success",
            "pushed": pushed, "reads": [{"start": a, "end": b} for a, b in reads], "unread": unread}


def test_green_is_the_last_needed_check_and_its_first_pass():
    rows = [check("verify", 3), check("verify", 40), check("validate", 9), check("tests (1)", 30)]
    assert rw.green_at(rows) == rw.ts(z(9))


def test_a_needed_check_that_did_not_pass_is_not_green():
    assert rw.green_at([check("verify", 3), check("validate", 9, "failure")]) is None
    assert rw.green_at([check("verify", 3)]) is None


def test_the_verdict_is_the_end_of_both_reads():
    rows = [status("failure", 1, FLOOR), status("pending", 5, "risk hold (high): APPROVE"), status("success", 30)]
    assert rw.verdict_at(rows) == (rw.ts(z(30)), "success")


def test_what_nobody_read_is_no_verdict():
    for text in (FLOOR, "carried from b3c7 (receipt-only delta): APPROVE", "light lane, size S: APPROVE"):
        assert rw.verdict_at([status("success", 5, text)]) == (None, None)
    assert rw.verdict_at([status("success", 5, context="kipi/codex-approved")]) == (None, None)


def test_a_verdict_before_the_tests_waited_for_nothing():
    assert rw.waits([head(600, verdict=300)], 900)[0]["wait"] == 0


def test_a_green_commit_without_a_verdict_counts_until_the_next_push():
    got = rw.waits([head(60), head(660, verdict=720, pushed=600)], 9999)
    assert [(h["wait"], h["verdict"]) for h in got] == [(9, "none"), (1, "success")]


def test_a_carried_commit_is_left_out():
    assert rw.waits([head(60, unread=True)], 9999) == []


def test_the_minutes_are_split_and_add_up():
    reads = [{"start": 100, "end": 200}, {"start": 150, "end": 260}, {"start": 300, "end": 350}]
    got = rw.split(40, 400, reads)
    assert got == {"before a read": 60, "reading": 210, "between reads": 90}
    assert sum(got.values()) == 360
    assert rw.split(40, 400, []) == {"never read": 360}
    assert rw.split(40, 400, [{"start": 1, "end": 30}]) == {"between reads": 360}


def test_readers_and_reads_without_a_verdict(tmp_path):
    (tmp_path / "codex").mkdir()
    name = "o_r__pr-7-20261224-{}.md"
    (tmp_path / name.format("100000")).write_text("bedrock_review: us.moonshotai.kimi-k3.1 ran 4 commands\n")
    (tmp_path / name.format("110000")).write_text("Reading additional input from stdin...\n")
    (tmp_path / "codex" / name.format("120000")).write_text("## Findings\n")
    (tmp_path / "codex" / (name.format("130000") + ".no-verdict")).write_text("")
    # Not reads: a seat with no credits, a live marker, another pull request.
    for other in (name.format("100000") + ".codex-primary-failed", name.format("100000") + ".live",
                  "o_r__pr-77-20261224-100000.md"):
        (tmp_path / other).write_text("x")
    got = rw.reads(tmp_path, "o/r", 7)
    assert [(r["who"], r["seat"], r["verdict"]) for r in got] == [
        ("kimi", "first", True), ("codex", "first", True), ("opus", "second", True), ("opus", "second", False)]


def test_an_empty_file_is_never_a_read_of_hours(tmp_path):
    (tmp_path / "o_r__pr-7-20200101-000000.md.no-verdict").write_text("")
    (r,) = rw.reads(tmp_path, "o/r", 7)
    assert r["end"] - r["start"] == rw.LONGEST


GH = """#!{py}
import json, sys
path = sys.argv[2]
for key, rows in json.load(open({data!r})):
    if key in path:
        print(json.dumps([rows] if "--slurp" in sys.argv else rows)); sys.exit(0)
sys.exit("no answer for " + path)
"""


def run(tmp, rows, *flags):
    data, box = tmp / "rows.json", tmp / "bin"
    data.write_text(json.dumps(rows))
    box.mkdir()
    (box / "gh").write_text(GH.format(py=sys.executable, data=str(data)))
    (box / "gh").chmod(0o755)
    (tmp / "reviews").mkdir(exist_ok=True)
    return subprocess.run([sys.executable, str(SCRIPT), "--repo", "o/r", "--reviews", str(tmp / "reviews"), *flags],
                          env={**os.environ, "PATH": f"{box}:/usr/bin:/bin"}, capture_output=True, text=True, timeout=60)


def pull(n, merged):
    return {"number": n, "title": "t", "merged_at": merged and z(merged), "draft": False}


def live(*pulls):
    sha = "b" * 40
    return [["/commits?per_page", [{"sha": sha}]],
            ["check-runs", {"check_runs": [check("verify", 3), check("validate", 9)]}],
            ["statuses", [status("success", 21)]], ["pulls?", list(pulls)], ["pulls/7", pull(7, 40)]]


def test_the_whole_run_gives_the_number(tmp_path):
    r = run(tmp_path, live(pull(7, 40), pull(8, None)), "--json")
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert (got["prs"], got["median_all"], got["median_slot"], got["median_read"]) == (1, 12, 12, 0)
    assert got["goal_met"] is True


def test_a_read_without_a_verdict_misses_the_goal(tmp_path):
    (tmp_path / "reviews").mkdir()
    (tmp_path / "reviews" / "o_r__pr-7-20261224-100000.md.no-verdict").write_text("x")
    got = json.loads(run(tmp_path, live(pull(7, 40)), "--json").stdout)
    assert (got["reads_without_verdict"], got["median_all"], got["goal_met"]) == (1, 12, False)


def test_no_answer_from_github_is_no_number(tmp_path):
    r = run(tmp_path, [["pulls?", [pull(7, 40)]]])
    assert r.returncode == 1 and r.stdout == "" and "no number" in r.stderr
