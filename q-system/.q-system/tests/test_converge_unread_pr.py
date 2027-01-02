"""converge.sh does not take a PR list it could not read for "no PR" (ASK-7444).

On a refused read it stopped with exit 7, charged the ticket one of its three attempts and paged that
no PR was opened. The driver is the shipped one; gh, the worker and the page sink are stand-ins.
"""
import json
import subprocess
from pathlib import Path

import pytest

CONVERGE = Path(__file__).resolve().parents[1] / "scripts" / "converge.sh"
# GitHub's words, from dispatch.log. gh exits 1 with them, the shared reader exits 75.
REFUSED = "GraphQL: API rate limit already exceeded for user ID 1."


@pytest.fixture
def run(tmp_path):
    for d in ("bin", "state/pr-reviews"):
        (tmp_path / d).mkdir(parents=True)
    for name, body in {"worker": "exit 0", "notify": f"echo \"$*\" >> '{tmp_path}/pages'"}.items():
        (tmp_path / "bin" / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / "bin" / name).chmod(0o755)
    (tmp_path / "floor.json").write_text('{"refuse_worktree_below_gb": 0}')

    def go(refuse="", code=1, args=()):
        """refuse: "open" or "merged", the list that GitHub refuses. Every other list is empty."""
        (tmp_path / "bin/gh").write_text(f"""#!/bin/bash
case "$*" in "pr list"*"--state merged"*) list=merged ;; "pr list"*) list=open ;; *) exit 0 ;; esac
[ "$list" = "{refuse}" ] && {{ echo '{REFUSED}' >&2; exit {code}; }}
case "$*" in *" -q "*) ;; *) echo '[]' ;; esac
""")
        (tmp_path / "bin/gh").chmod(0o755)
        p = subprocess.run(["bash", str(CONVERGE), "--issue", "ASK-999", "--max-rounds", "2", *args],
                           capture_output=True, text=True, timeout=120, env={
            "PATH": f"{tmp_path}/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": str(tmp_path), "KIPI_STATE_DIR": str(tmp_path / "state"),
            "KIPI_LINEAR_CLAIMS": str(tmp_path / "claims"), "KIPI_CONVERGE_WORKER": str(tmp_path / "bin/worker"),
            "KIPI_NOTIFY": str(tmp_path / "bin/notify"), "KIPI_WORKTREE_REAPER_CONFIG": str(tmp_path / "floor.json")})
        ledger = tmp_path / "state/linear-worker-attempts.json"
        rows = json.loads(ledger.read_text()) if ledger.exists() else {}
        return p.returncode, rows.get("ASK-999", {}).get("count", 0), (tmp_path / "pages").exists(), p.stdout + p.stderr

    return go


@pytest.mark.parametrize("code", [1, 75])
@pytest.mark.parametrize("which", ["open", "merged"])
def test_a_refused_list_charges_nothing_and_pages_nobody(run, which, code):
    rc, attempts, paged, said = run(which, code)
    assert (rc, attempts, paged) == (9, 0, False), said
    assert "could not read from GitHub whether sana/ask-999 has a PR" in said


def test_an_empty_list_is_still_no_pr(run):
    rc, attempts, paged, said = run()
    assert (rc, attempts, paged) == (7, 1, True), said


def test_a_dry_run_says_it_could_not_read(run):
    rc, _, _, said = run("open", args=("--dry",))
    assert rc == 9 and "pr=none" not in said, said
