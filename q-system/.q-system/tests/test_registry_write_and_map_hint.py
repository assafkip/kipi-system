#!/usr/bin/env python3
"""ASK-2860 round 3: the registry write follows a root symlink, keeps its .bak
out of the repo root, and `kipi linear map` names where it looked.

Scar: os.replace on a root symlink swapped the link for a plain file, so the live
copy under ~/.config/kipi never got the new instance. Tmp tree only, no live path.
"""
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _registration_block():
    src = (ROOT / "kipi-new-instance.sh").read_text()
    m = re.search(r'python3 -c "\n(import json\nreg = .*?)\n"\n', src, re.S)
    assert m, "registration block not found"
    return m.group(1)


def test_registry_write_follows_symlink_and_bak_is_beside_target(tmp_path):
    live = tmp_path / "cfg" / "instance-registry.json"
    live.parent.mkdir()
    live.write_text(json.dumps({"instances": []}))
    repo = tmp_path / "repo"
    repo.mkdir()
    link = repo / "instance-registry.json"
    link.symlink_to(live)
    inst = tmp_path / "inst"
    inst.mkdir()
    code = (_registration_block()
            .replace("$REGISTRY", str(link)).replace("$INST_NAME", "x")
            .replace("$INST_PATH", str(inst)).replace("$PREFIX", "p"))
    code = code.replace("$(cd \"%s\" && pwd)" % inst, str(inst))
    subprocess.run(["python3", "-c", code], check=True, capture_output=True)
    assert link.is_symlink(), "root symlink was replaced by a plain file"
    assert [i["name"] for i in json.loads(live.read_text())["instances"]] == ["x"]
    assert (tmp_path / "cfg" / "instance-registry.json.bak").exists()
    assert not list(repo.glob("*.bak")), "backup landed in the repo root"


def test_linear_map_names_where_it_looked(tmp_path):
    env = dict(os.environ, KIPI_REGISTRY=str(tmp_path / "nope.json"), HOME=str(tmp_path))
    r = subprocess.run(["bash", str(ROOT / "kipi"), "linear", "map"], env=env,
                       capture_output=True, text=True, cwd=ROOT)
    out = r.stdout + r.stderr
    assert "no fleet registry" in out and "Traceback" not in out, out
