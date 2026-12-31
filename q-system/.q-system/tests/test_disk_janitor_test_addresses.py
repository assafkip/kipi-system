"""The temp-repo rule's exact test addresses come from the tests that make them.

One fast scan: test files and scripts from git ls-files, one regex for the
user.email / GIT_AUTHOR_EMAIL / GIT_COMMITTER_EMAIL values they set. A new
made-up address fails here until it is added to TEST_ADDRESSES. t@t.co is left
out on purpose: it is this repo's own git identity and the janitor's control
for a real author.
"""
import importlib.util
import pathlib
import re
import subprocess

REPO = pathlib.Path(__file__).resolve().parents[3]
SCRIPT = REPO / "q-system/.q-system/scripts/disk_janitor.py"

EMAIL_ASSIGN_RE = re.compile(
    r"""(?i)(?:user\.email|GIT_AUTHOR_EMAIL|GIT_COMMITTER_EMAIL)["']?[ \t]*"""
    r"""(?:=|:|,|\s)[ \t]*["']?([^\s"',;\]\)]+)""")

LEFT_OUT = {
    "t@t.co": "this repo's own git identity, and the janitor's real-author control",
    "noreply@github.com": "GitHub's own committer address: every real merge on main carries it",
}


def _janitor():
    spec = importlib.util.spec_from_file_location("disk_janitor_addresses", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _is_test_file(rel):
    parts = rel.split("/")
    return parts[-1].startswith("test") or "test" in parts[:-1] or "tests" in parts[:-1]


def _addresses():
    rels = subprocess.run(["git", "-C", str(REPO), "ls-files", "--",
                           "q-system", "plugins", "automation"],
                          check=True, capture_output=True, text=True).stdout.split()
    found = set()
    for rel in rels:
        if not _is_test_file(rel):
            continue
        try:
            text = (REPO / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in EMAIL_ASSIGN_RE.finditer(text):
            value = match.group(1)
            if "@" in value and not value.startswith("$"):
                found.add(value)
    return found


def test_every_test_repo_address_is_exact_or_left_out_on_purpose():
    exact = _janitor().TEST_ADDRESSES
    found = _addresses()
    assert found, "the scan found no addresses; its paths or regex are broken"
    assert not set(LEFT_OUT) & set(exact), "an address left out on purpose is on the list"
    missing = sorted(found - set(LEFT_OUT) - set(exact))
    assert not missing, "add these made-up addresses to TEST_ADDRESSES exactly, or LEFT_OUT: %s" % missing


def test_local_is_not_a_blanket_test_domain():
    janitor = _janitor()
    assert janitor.is_test_address("sweep@test.local")
    assert janitor.is_test_address("t@t.local")
    assert not janitor.is_test_address("someone@Some-Mac.local")
    assert not janitor.is_test_address("t@t.co")


def test_the_global_identity_of_this_mac_is_no_test_address():
    """PR 1745, second reader: a rule for all of .invalid took ci@kipi.invalid with it, and
    every repo without its own identity commits as that."""
    janitor = _janitor()
    for real in ("ci@kipi.invalid", "CI@kipi.invalid", "someone@new.test", "me@example.com",
                 "noreply@github.com"):
        assert not janitor.is_test_address(real), real
