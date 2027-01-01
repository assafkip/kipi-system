"""The made-up world of the worker tests waits only for what a test looks at (ASK-8014)."""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))
import road_world  # noqa: E402


@pytest.fixture
def world(tmp_path):
    with road_world.world(tmp_path) as one:
        yield one


def until(true):
    end = time.monotonic() + 30
    while not true():
        assert time.monotonic() < end, "it did not happen in 30 s"
        time.sleep(0.05)


def test_only_the_wait_between_two_reads_of_the_head_returns_at_once(world):
    def took(seconds):
        start = time.monotonic()
        subprocess.run(["bash", "-c", f"sleep {seconds}"], env=world.env, check=True)
        return time.monotonic() - start
    assert took("3") < 3
    assert took("1") >= 1


def test_the_second_reader_answers_after_a_look_and_stays_until_the_next_one(world):
    head = "a" * 40

    def look():
        said = subprocess.run([world.top / "bin/gh", "api", f"repos/o/kipi-system/commits/{head}/statuses?per_page=100"],
                              env=world.env, capture_output=True, text=True, check=True)
        return json.loads(said.stdout)[0]["description"]
    state = json.loads((world.top / "gh.json").read_text())
    (world.top / "gh.json").write_text(json.dumps({**state, "opened": True}))
    (world.top / "second-says").write_text("approve\n")
    (world.top / "reads").write_text("read\n")
    look()   # one from before the start, as the worker's own: it does not count
    reader = subprocess.Popen([world.top / "bin/pr-review-agent.sh", head], env=world.env, stdout=subprocess.DEVNULL)
    until(lambda: world.count("seconds"))
    assert "APPROVE" not in look()
    until(lambda: world.count("gh.calls", "POST"))
    time.sleep(0.5)
    assert reader.poll() is None, "it left before the worker saw its answer"
    assert "APPROVE" in look()
    reader.wait(timeout=30)
