"""road-replay.py names every pull request where the road judge and the separate expectation differ
(ASK-3829). A real small git repository in tmp_path; `gh` is a stand-in, nothing reaches GitHub."""
from __future__ import annotations

import json
import runpy
import subprocess
from pathlib import Path

import pytest

RR = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/road-replay.py"))

ORDER = "---\nid: ASK-1\nstatus: %s\nallowed_files:\n  - a.py\ndisallowed_files: []\n---\n"
GATED = ORDER.replace("status:", "bypass_check: x 'a b'\nstatus:")   # it ends in a quoted argument
ROW = {"issue_id": "ASK-1", "closed_at": "2026-12-28T04:00:00Z", **{f: "2026-12-28T01:00:00Z" for f in RR["FIELDS"]}}


@pytest.fixture()
def hub(tmp_path):
    """The hosted side: `main`, and one refs/pull/<n>/head per case."""
    origin, here = tmp_path / "origin", tmp_path / "here"

    def git(*args, at=origin):
        return subprocess.run(["git", "-C", str(at), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                              capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout.strip()

    def commit(files):
        for path, text in files.items():
            (origin / path).parent.mkdir(parents=True, exist_ok=True)
            (origin / path).write_text(text)
        git("add", "-A")
        git("commit", "-qm", "c")
        return git("rev-parse", "HEAD")

    def pull(n, *steps):
        git("checkout", "-q", "--detach", "main")
        sha = ""
        for step in steps:
            sha = commit(step(sha) if callable(step) else step)
        git("update-ref", f"refs/pull/{n}/head", sha)
        git("checkout", "-q", "main")

    origin.mkdir()
    git("init", "-qb", "main")
    commit({"a.py": "a\n" * 20, "b.py": "b\n"})
    git("clone", "-q", str(origin), str(here), at=tmp_path)
    return here, pull, git


def close(**over):
    return lambda sha: {".prd-os/issues/ASK-1.md": ORDER % "closed",
                        ".prd-os/receipts.d/r.jsonl": json.dumps({**ROW, "commit_sha": sha, **over}) + "\n"}


def work(**files):
    return {".prd-os/issues/ASK-1.md": ORDER % "in-progress", **{f"{k}.py": v for k, v in files.items()}}


CASES = {
    1: ((work(a="new\n"), close()), True, ""),
    2: (({"a.py": "new\n"},), False, "no order"),
    3: ((work(a="new\n"),), False, "in-progress"),
    4: ((work(a="new\n"), close(reviewed_at=None)), False, "reviewed_at"),
    5: ((work(a="new\n", b="new\n"), close()), False, "outside: b.py"),
    6: ((work(a="new\n"), close(), {"a.py": "later\n"}), False, "after the review: a.py"),
    7: (({".prd-os/prds/p.md": "p\n"},), True, ""),
    9: ((work(a="new\n") | {".prd-os/issues/ASK-1.md": GATED % "in-progress"},
         lambda sha: close()(sha) | {".prd-os/issues/ASK-1.md": GATED % "closed", ".prd-os/gates.d/g.jsonl":
                                     json.dumps({"issue_id": "ASK-1", "command": "x 'a b'"})}), True, ""),
    8: ((work(a="new\n"), close(), {".prd-os/gates.d/g.jsonl": '{"issue_id": "ASK-1", "command": "x"}'}),
        False, "gates.d"),
    10: ((work(a="a\n" * 8 + "new\n" + "a\n" * 12), close(), {"a.py": "a\n" * 14 + "new\n" + "a\n" * 6}),
         False, "after the review: a.py"),   # moved among equal lines: only the @@ line of the patch tells
}


def test_the_expected_answer_of_each_shape(hub):
    here, pull, _ = hub
    for n, (steps, _, _) in CASES.items():
        pull(n, *steps)
    repo = RR["Repo"](str(here))
    repo.git("fetch", "-q", "origin", "+refs/pull/*/head:refs/road-replay/*")
    for n, (_, green, word) in CASES.items():
        got, why = RR["expect"](repo, f"refs/road-replay/{n}")
        assert (got, word in " ".join(why)) == (green, True), (n, why)


@pytest.mark.parametrize("wrong, code", [(None, 0), (0, 1), (3, 1)])
def test_a_judge_with_one_wrong_answer_is_named(hub, tmp_path, monkeypatch, capsys, wrong, code):
    """PR 1 was merged with a merge commit. PR 2 has no order: a wrong or missing answer fails the replay."""
    here, pull, git = hub
    for n in (1, 2):
        pull(n, *CASES[n][0])
    git("merge", "-q", "--no-ff", "--no-edit", "refs/pull/1/head")
    merge, was = git("rev-parse", "main", "main^1").split()
    fake = tmp_path / "bin/gh"
    fake.parent.mkdir()
    fake.write_text('#!/bin/sh\ncase "$*" in *"--state open"*) echo 2;; *) echo 1 ' + merge + ";; esac\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin")
    said = {("1", was): (0, "road: GREEN"), ("2", "HEAD"): (2 if wrong is None else wrong, "road: WAITING no order")}
    monkeypatch.setitem(RR["main"].__globals__, "judge", lambda: lambda n, cwd, main: said[n, main])
    assert RR["main"](["--dir", str(here)]) == code
    out = capsys.readouterr().out
    assert ("#2 expected WAITING: no order" in out, "#1 expected" in out) == (code == 1, False)
    assert "open with no order: 1 of 1: #2" in out
