"""Loads one agent-file check from the store and gives its tests to the calling module.

The check bodies are kept in the store, beside the files they read. rule_gate needs a
tracked enforcer that names each Rule-ID, so each check keeps its test file here, and
that file's docstring carries the IDs: the check reads it back (ENFORCER_FILE).

With no store on the machine the result is ONE skipped test with one line, never a
module-level skip: pytest ends with exit 5 when a file collects nothing, and a gate
reads that as red.
"""
import importlib.util
import os
from pathlib import Path

import pytest

KIPI = Path(__file__).resolve().parents[3]
DEFAULT = Path.home() / "projects/consulting/q-consult/private-store/kipi-system"


def store():
    return Path(os.environ.get("KIPI_PRIVATE_STORE") or DEFAULT)


def load(test_file, into):
    enforcer = Path(test_file).resolve()
    check = store() / "checks" / enforcer.name.replace("test_", "check_", 1)
    if not check.is_file():
        def test_store_check():
            pytest.skip(f"{check.name}: no store on this machine, nothing was checked")
        into["test_store_check"] = test_store_check
        return
    spec = importlib.util.spec_from_file_location(check.stem, check)
    mod = importlib.util.module_from_spec(spec)
    mod.KIPI, mod.ENFORCER_FILE = KIPI, enforcer
    spec.loader.exec_module(mod)
    found = {n: f for n, f in vars(mod).items() if n.startswith("test_") and callable(f)}
    assert found, f"{check}: holds no test, so a green run would prove nothing"
    into.update(found)
