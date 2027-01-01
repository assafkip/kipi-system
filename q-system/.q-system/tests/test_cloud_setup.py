"""cloud-setup.sh is safe to run twice, and says so when a tool is missing (ASK-8015).

Every command the script calls is a stub in a temp folder, and that folder is the whole PATH.
Nothing is installed and no network is used. The stubs write each install to a log, so
"the second run installs nothing" is counted, not read from the output.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "q-system/.q-system/scripts/cloud-setup.sh"
DECLARED = ROOT / "q-system/.q-system/requirements-verify.txt"
TOOLS = ["pytest", "pytest-xdist", "pyyaml", "git-filter-repo", "lefthook", "gitleaks", "playwright-chromium"]
# What verify.sh needs on every machine. A package added there and not to the script turns this red.
DECLARED_PACKAGES = [line.strip() for line in DECLARED.read_text().splitlines()
                     if line.strip() and not line.startswith("#")]

# An "installed" tool is a file: a marker for a Python module, a stub on PATH for a command.
PYTHON3 = """#!/bin/bash
D="{d}"
tool() {{ printf '#!/bin/bash\\necho "%s"\\n' "$2" > "$D/bin/$1"; chmod +x "$D/bin/$1"; }}
case "$*" in
  "-m pip install"*)
    echo "pip $*" >> "$D/installs.log"
    [ -f "$D/refused" ] && read -r no < "$D/refused" && [[ "$*" == *" $no" ]] && exit 1
    case "$*" in
      *git-filter-repo*) tool git-filter-repo a1b2c3 ;;
      *lefthook==*) v="$*"; tool lefthook "${{v##*lefthook==}}" ;;
      *playwright*) touch "$D/playwright" ;;
      *pytest-xdist*) touch "$D/xdist" ;;
      *pyyaml*) touch "$D/yaml" ;;
      *pytest*) touch "$D/pytest" ;;
    esac ;;
  "-m pytest --version") [ -f "$D/pytest" ] && echo "pytest 9.0.0" ;;
  *"import xdist"*) [ -f "$D/xdist" ] && echo 3.8.0 ;;
  *"import yaml"*) [ -f "$D/yaml" ] && echo 6.0.3 ;;
  "-m playwright install chromium") echo "browser $*" >> "$D/installs.log"; touch "$D/browser" ;;
  *importlib.metadata*) echo 2.47.0 ;;
  *sync_playwright*) [ -f "$D/playwright" ] && [ -f "$D/browser" ] && echo 150.0.1 ;;
esac
"""
GO = """#!/bin/bash
D="{d}"
echo "go $*" >> "$D/installs.log"
v="$*"
printf '#!/bin/bash\\necho "%s"\\n' "${{v##*@v}}" > "$D/bin/gitleaks"; chmod +x "$D/bin/gitleaks"
"""


@pytest.fixture
def box(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("awk", "sed", "head", "dirname", "touch", "chmod"):
        (bin_dir / name).symlink_to(shutil.which(name))
    for name, text in (("python3", PYTHON3), ("go", GO)):
        (bin_dir / name).write_text(text.format(d=tmp_path))
        (bin_dir / name).chmod(0o755)
    return tmp_path


def run(box):
    """One run: its result, and the installs it asked for."""
    log = box / "installs.log"
    log.write_text("")
    env = {"PATH": str(box / "bin"), "HOME": str(box), "CLOUD_SETUP_BIN": str(box / "bin")}
    r = subprocess.run([shutil.which("bash"), str(SCRIPT)], env=env, cwd=str(box),
                       capture_output=True, text=True, timeout=60, check=False)
    return r, log.read_text().splitlines()


def test_the_second_run_installs_nothing(box):
    first, installs = run(box)
    assert first.returncode == 0, first.stdout + first.stderr
    assert len(installs) == 8, installs  # seven tools, and the browser is its own download
    second, again = run(box)
    assert second.returncode == 0, second.stdout + second.stderr
    assert again == [], f"the second run installed again: {again}"
    assert second.stdout == first.stdout
    assert [line.split()[0] for line in second.stdout.splitlines()] == TOOLS


def test_a_tool_that_is_missing_at_the_end_fails_the_run(box):
    os.remove(box / "bin/go")
    r, _ = run(box)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "gitleaks MISSING" in r.stdout


@pytest.mark.parametrize("package", DECLARED_PACKAGES)
def test_a_declared_package_that_does_not_import_fails_the_run(box, package):
    (box / "refused").write_text(package + "\n")
    r, _ = run(box)
    assert r.returncode == 1, r.stdout + r.stderr
    assert package + " MISSING" in r.stdout.splitlines()


def test_an_old_lefthook_is_replaced_by_the_version_the_checks_pin(box):
    pin = re.search(r"lefthook==([\d.]+)", (ROOT / ".github/workflows/validate.yml").read_text())[1]
    old = box / "bin/lefthook"
    old.write_text("#!/bin/bash\necho 0.0.1\n")
    old.chmod(0o755)
    r, _ = run(box)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "lefthook " + pin in r.stdout.splitlines()
