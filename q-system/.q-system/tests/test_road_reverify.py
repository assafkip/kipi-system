"""A pull request is re-verified by main's copy of ci_reverify.py and not by its own (ASK-3829, step C2)."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.skipif(not (ROOT / "instance-registry.json").is_file(), reason="only the skeleton has verify.yml")


def steps():
    """The steps of the job `verify` as (run, working-directory, the classifier it names), without a YAML package."""
    found = []
    job = re.split(r"\n  (?=[\w-]+:\n)", (ROOT / ".github/workflows/verify.yml").read_text().split("\njobs:")[1])[1]
    assert job.startswith("verify:\n")   # another job of that file has a `worktree add` of its own
    for text in re.split(r"\n      - ", job)[1:]:
        ran = re.search(r"^ *run: (.+)$", text, re.M)
        place = re.search(r"^ *working-directory: (.+)$", text, re.M)
        sizer = re.search(r"^ *KIPI_SIZE_CLASSIFIER: (.+)$", text, re.M)
        found.append((ran and ran[1], place and place[1], sizer and sizer[1]))
    return found


def test_a_pr_that_rewrites_the_checker_is_checked_by_mains_copy(tmp_path):
    """The two commands of verify.yml on GitHub's own shape: HEAD merges the PR (second parent) into main (first)."""
    repo, tool = tmp_path / "repo", Path("plugins/kipi-dsse/scripts/ci_reverify.py")
    sizer = Path("q-system/.q-system/scripts/change-size.py")   # the checker loads this one into itself
    for path in (tool, sizer):
        (repo / path).parent.mkdir(parents=True)

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(repo), *args], check=True)
    git("init", "-qb", "main")
    (repo / tool).write_text("import os, sys\nprint('main', sys.argv[1:], open(os.environ['KIPI_SIZE_CLASSIFIER']).read())\n")
    (repo / sizer).write_text("main's sizer")
    git("add", ".")
    git("commit", "-qm", "main")
    git("checkout", "-qb", "pr")
    (repo / tool).write_text("print('forged')\n")
    (repo / sizer).write_text("forged")
    git("commit", "-qam", "pr")
    git("checkout", "-q", "main")
    git("merge", "-q", "--no-ff", "-m", "m", "pr")
    said = ""
    for ran, place, named in steps():
        if ran and ("worktree add" in ran or "ci_reverify.py" in ran):
            where, named = (str(x).replace("${{ runner.temp }}", str(tmp_path)) for x in (place or repo, named))
            said += subprocess.run(["bash", "-ec", ran], cwd=where, text=True, capture_output=True, check=True,
                                   env={"PATH": os.environ["PATH"], "RUNNER_TEMP": str(tmp_path),
                                        "GITHUB_WORKSPACE": str(repo), "KIPI_SIZE_CLASSIFIER": named}).stdout
    # git itself says "HEAD is now at ..." first
    assert "\nmain [" in said and f"'--repo', '{repo}'" in said
    assert "main's sizer" in said and "forged" not in said
