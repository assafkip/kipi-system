"""ASK-3829 step K2: a session's build and repair go to Kimi by one command, prd_road.py build."""
import json
import os
import shlex

import pytest

from test_prd_road import CHANGE, CHANGES_BODY, PR, REPO, ROUNDS, _git, _keep, _reviewed, _road, _setup, _verified


def _door(tmp_path, body):
    """A stand-in for fleet-run.sh that keeps its arguments, one per line of JSON."""
    door = tmp_path / "door.sh"
    door.write_text("#!/bin/bash\npython3 -c 'import json,sys; print(json.dumps(sys.argv[1:]))' \"$@\" >> "
                    f"{shlex.quote(str(tmp_path / 'asked'))}\n{body}\n")
    return {"KIPI_FLEET_RUN": str(door), "KIPI_STATE_DIR": str(tmp_path / "state")}


def _asked(tmp_path):
    kept = tmp_path / "asked"
    return [json.loads(line) for line in kept.read_text().splitlines()] if kept.exists() else []


def _opened(tmp_path, change=CHANGE):
    repo, payload = _setup(tmp_path, change)
    r, _ = _road(repo, "open", payload)
    assert r.returncode == 0, r.stdout + r.stderr
    _keep(repo, "the order")
    return repo


def test_a_build_goes_to_kimi_first_with_the_order_and_ends_with_the_orders_own_check(tmp_path):
    repo = _opened(tmp_path)
    r, out = _road(repo, "build", env=_door(tmp_path, "echo '# built' >> scripts/tool.py; echo done"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "kimi" in out["built_by"] and out["edited"] == ["scripts/tool.py"] and out["findings"] == []
    (args,) = _asked(tmp_path)
    assert args[:2] == ["build", "--model"] and "kimi" in args[2] and args[args.index("--dir") + 1] == str(repo.resolve())
    assert "it works" in args[-1] and "tests/test_tool.py" in args[-1], "the order's own text goes along"
    assert _git(repo, "status", "--porcelain").strip() == "M scripts/tool.py", "nothing is committed for the builder"


def test_a_repair_gets_the_open_findings_and_names_its_builder(tmp_path):
    repo = _verified(tmp_path)
    _keep(repo, "the order")
    env = {**_reviewed(repo, tmp_path, 1, "failure", CHANGES_BODY), **_door(tmp_path, "echo '# repair' >> scripts/tool.py")}
    r, out = _road(repo, "build", env=env, more=("--pr", str(PR), "--repo", REPO))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "kimi" in out["built_by"] and out["findings"], out
    for row in ROUNDS[0]:
        assert row.split("|")[1] in _asked(tmp_path)[0][-1], "each finding goes along in its own words"


def test_a_down_kimi_goes_to_ergo_with_one_reason(tmp_path):
    """The real fleet-run.sh; only the network and opencode are stand-ins."""
    repo = _opened(tmp_path)
    ergo = tmp_path / "opencode"
    ergo.write_text(f"#!/bin/bash\necho '# by ergo' >> {shlex.quote(str(repo / 'scripts/tool.py'))}\n")
    ergo.chmod(0o755)
    env = {"KIPI_BEDROCK_PROBE": 'case "$1" in *kimi*) exit 1 ;; esac', "KIPI_OPENCODE_BIN": str(ergo),
           "KIPI_STATE_DIR": str(tmp_path / "state"), "KIPI_FLEET_REAL_SHELL": "/bin/bash", "HOME": os.environ["HOME"]}
    r, out = _road(repo, "build", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ergo" in out["built_by"] and out["why"].count("did not answer a probe") == 1 and "kimi" in out["why"]


@pytest.mark.parametrize("body, code, why", [
    ("sed -i.bak 's/42/41/' scripts/tool.py; rm scripts/tool.py.bak", 3, "by hand"),   # the order's check is red
    ("echo nothing to do", 3, "no edit"),
    ("echo '# half' >> scripts/tool.py; exit 1", 3, "ended with exit 1"),
    ("echo 'bedrock is unreachable'; exit 75", 75, "bedrock is unreachable")])
def test_what_is_no_repair_says_whose_turn_it_is(tmp_path, body, code, why):
    repo = _opened(tmp_path)
    r, out = _road(repo, "build", env=_door(tmp_path, body))
    assert r.returncode == code and why in out["why"], r.stdout + r.stderr
    assert "kimi" in out["built_by"]


def test_nothing_is_built_without_an_open_order_or_onto_an_edit_that_is_not_committed(tmp_path):
    env = _door(tmp_path, "echo '# built' >> scripts/tool.py")
    for name in ("no-order", "edited"):
        (tmp_path / name).mkdir()
    repo, _ = _setup(tmp_path / "no-order", CHANGE)
    assert _road(repo, "build", env=env)[0].returncode == 2
    repo = _opened(tmp_path / "edited")
    (repo / "scripts/tool.py").write_text("half of an edit\n")
    assert _road(repo, "build", env=env)[0].returncode == 2
    assert _asked(tmp_path) == []
